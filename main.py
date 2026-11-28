"""Step 3: feedback loop and main program (ALGORITHM 3).

Usage (in the folder "PoL Code Test"):
    python main.py                       # default: I = 100,000, 3 SA runs per day, max. 5 iterations
    python main.py --iters 1000000 --runs 10 --max-iter 5 --workers 4
    python main.py --max-iter 1          # purely sequential procedure without feedback loop

Results are written to ./results/ (CSV and JSON).
"""
from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from config import DAYS, SHIFTS, SLOT_LEN, Params
from step0_data import jobs_frame, prepare, slots_overlapping
from step1_shifts import solve_shifts
from step2_sa import CAR, DayInstance, simulated_annealing

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_XLSX = os.path.join(HERE, "registos seniorbiz_anonimizado.xlsx")


def hhmm(t: float) -> str:
    t = int(round(t)) + 480
    return f"{t // 60:02d}:{t % 60:02d}"


def _solve_day(args):
    """One day, R SA runs, returns the best solution (lines 5 and 6). Top level for multiprocessing."""
    inst, sa_prm, runs, base_seed = args
    best = None
    for seed in range(1, runs + 1):
        res = simulated_annealing(inst, sa_prm, seed=base_seed + seed)
        if best is None or res.cost < best.cost:
            best = res
    return inst.day, best


def solve_week(prep, plan, prm: Params, iteration: int):
    insts = []
    for d in range(7):
        K = plan.K[d]
        insts.append(DayInstance.build(d, prep.jobs[d], K, [plan.e[d][k] for k in K],
                                       [plan.l[d][k] for k in K], prep.tau_car, prep.tau_walk, prm.sa.V))
    tasks = [(inst, prm.sa, prm.main.runs, 1000 * iteration) for inst in insts]
    if prm.main.workers > 1:
        with ProcessPoolExecutor(prm.main.workers) as ex:
            out = dict(ex.map(_solve_day, tasks))
    else:
        out = dict(map(_solve_day, tasks))
    return insts, out


def critical_slots(insts, results, plan, prm: Params):
    """Lines 7 to 12."""
    crit = set()
    for inst in insts:
        d, res = inst.day, results[inst.day]
        for j, job in enumerate(inst.jobs):
            tj = max((v for (jj, _), v in res.tard.items() if jj == j), default=0.0)
            if tj > prm.main.theta_tard or inst.critical[j]:
                crit |= {(d, t) for t in slots_overlapping(job.a, job.b)}
        for k_loc, ot in enumerate(res.OT):
            if ot > prm.main.theta_OT:
                k = inst.nurse_ids[k_loc]
                _, l = SHIFTS[plan.shift_of[d][k]]
                crit.add((d, l // SLOT_LEN - 1))       # last slot of the shift
    return crit


def write_outputs(outdir, prep, plan, insts, results, history, prm):
    os.makedirs(outdir, exist_ok=True)
    jobs_frame(prep).to_csv(os.path.join(outdir, "jobs.csv"), index=False)
    pd.DataFrame(prep.r, index=DAYS).to_csv(os.path.join(outdir, "demand_r_final.csv"))
    prep.nodes.to_csv(os.path.join(outdir, "nodes.csv"), index=False)

    # shift plan caregiver x day
    tab = pd.DataFrame("off", index=[f"Caregiver {k + 1}" for k in range(prm.shift.n_nurses)], columns=DAYS)
    for d in range(7):
        for k, s in plan.shift_of[d].items():
            tab.iat[k, d] = s
    tab.to_csv(os.path.join(outdir, "shift_plan.csv"))

    rows, kpis = [], {}
    for inst in insts:
        d, res = inst.day, results[inst.day]
        for k_loc, route in res.routes.items() if isinstance(res.routes, dict) else enumerate(res.routes):
            k = inst.nurse_ids[k_loc]
            for pos, (j, s) in enumerate(route):
                job = inst.jobs[j]
                rows.append({
                    "day": DAYS[d], "caregiver": k + 1, "shift": plan.shift_of[d][k],
                    "mode": "car" if res.mu[k_loc] == CAR else "walk", "pos": pos + 1,
                    "job": job.jid, "patient": job.patient, "slot": job.slot, "q": job.q,
                    "window": f"{hhmm(job.a)}-{hhmm(job.b)}", "start": hhmm(s),
                    "end": hhmm(s + job.p), "duration": job.p, "tardiness": res.tard.get((j, k_loc), 0.0),
                })
        kp = dict(res.kpi)
        kp = {key: ({str(a + 1): b for a, b in v.items()} if isinstance(v, dict) and key != "moves" else v)
              for key, v in kp.items()}
        if "car_nurses" in kp:
            kp["car_nurses"] = [k + 1 for k in kp["car_nurses"]]
        kpis[DAYS[d]] = kp
    pd.DataFrame(rows).to_csv(os.path.join(outdir, "routes.csv"), index=False)

    summary = {
        "understaffing_U": plan.U,
        "shift_model_status": plan.status,
        "solver": plan.solver,
        "shift_model_log": plan.log,
        "iterations": history,
        "week": {
            "travel_time": sum(k.get("travel_total", 0) for k in kpis.values()),
            "tardiness_sum": sum(k.get("tard_sum", 0) for k in kpis.values()),
            "tardiness_max": max(k.get("tard_max", 0) for k in kpis.values()),
            "overtime": sum(k.get("OT_total", 0) for k in kpis.values()),
            "critical_jobs": sum(k.get("n_critical", 0) for k in kpis.values()),
        },
        "days": kpis,
    }
    with open(os.path.join(outdir, "kpis.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False, default=float)
    return summary


def main(xlsx=DEFAULT_XLSX, prm: Params | None = None, outdir=os.path.join(HERE, "results")):
    prm = prm or Params()
    t0 = time.time()
    print("Step 0: data preparation ...")
    prep = prepare(xlsx, prm.data, prm.shift.n_nurses, prm.sa.V, prm.shift.n_max)
    print(f"  Jobs per day: " + ", ".join(f"{DAYS[d]} {len(J)}" for d, J in prep.jobs.items()))
    print(f"  tau_bar = {prep.tau_bar:.1f} min")

    history = []
    for it in range(1, prm.main.max_iter + 1):
        print(f"\nIteration {it}")
        plan = solve_shifts(prep.r, prm.shift)                                         # step 1
        print(f"  Step 1 ({plan.solver}): {plan.status}, understaffing U = {plan.U:.0f} slots, "
              f"caregivers per day {[len(plan.K[d]) for d in range(7)]}")
        insts, results = solve_week(prep, plan, prm, it)                               # step 2
        for d in range(7):
            k = results[d].kpi
            print(f"  {DAYS[d]}: f={results[d].cost:7.1f}  travel={k.get('travel_total', 0):4.0f}  "
                  f"tard.sum={k.get('tard_sum', 0):5.0f}  tard.max={k.get('tard_max', 0):4.0f}  "
                  f"OT={k.get('OT_total', 0):4.0f}  critical={k.get('n_critical', 0)}")
        crit = critical_slots(insts, results, plan, prm)                               # step 3
        history.append({"iter": it, "U": plan.U, "critical_slots": len(crit),
                        "cost": {DAYS[d]: results[d].cost for d in range(7)}})
        if not crit:
            print("  no critical slots, stopping")
            break
        if it < prm.main.max_iter:
            for d, t in crit:
                prep.r[d, t] += 1
            print(f"  {len(crit)} critical slots, r[d,t] increased")

    summary = write_outputs(outdir, prep, plan, insts, results, history, prm)
    print(f"\nWeek: {summary['week']}")
    print(f"Results in {outdir}  ({time.time() - t0:.0f} s)")
    return prep, plan, results, summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="APOIO SAD: shift and route planning")
    ap.add_argument("--xlsx", default=DEFAULT_XLSX)
    ap.add_argument("--out", default=os.path.join(HERE, "results"))
    ap.add_argument("--iters", type=int, help="SA iterations I per run (A19: 10^6)")
    ap.add_argument("--runs", type=int, help="SA runs per day (Ceschia: 10)")
    ap.add_argument("--max-iter", type=int, help="feedback iterations (1 = none)")
    ap.add_argument("--workers", type=int, help="processes for parallel days")
    ap.add_argument("--beta", type=float, help="buffer for staffing demand (A18)")
    ap.add_argument("--solver", choices=["auto", "gurobi", "cbc", "highs"], help="MILP solver for step 1")
    ap.add_argument("--no-n4", action="store_true", help="disable the weekend constraint (N4)")
    a = ap.parse_args()
    P = Params()
    if a.iters: P.sa.I = a.iters
    if a.runs: P.main.runs = a.runs
    if a.max_iter: P.main.max_iter = a.max_iter
    if a.workers: P.main.workers = a.workers
    if a.beta: P.data.beta = a.beta
    if a.solver: P.shift.solver = a.solver
    if a.no_n4: P.shift.weekend_max = None
    main(a.xlsx, P, a.out)
