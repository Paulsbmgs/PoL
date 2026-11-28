"""Schritt 3: Rueckkopplung und Hauptprogramm (ALGORITHMUS 3).

Aufruf (im Ordner "PoL Code Test"):
    python main.py                       # Standard: I = 100.000, 3 SA-Laeufe je Tag, max. 5 Iterationen
    python main.py --iters 1000000 --runs 10 --max-iter 5 --workers 4
    python main.py --max-iter 1          # reines Sequenzverfahren ohne Rueckkopplung

Ergebnisse landen in ./ergebnisse/ (CSV und JSON).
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
from step1_shifts import solve_shif21ts
from step2_sa import CAR, DayInstance, simulated_annealing

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_XLSX = os.path.join(HERE, "registos seniorbiz_anonimizado.xlsx")


def hhmm(t: float) -> str:
    t = int(round(t)) + 480
    return f"{t // 60:02d}:{t % 60:02d}"


def _solve_day(args):
    """Ein Tag, R SA-Laeufe, beste Loesung zurueck (Zeilen 5 und 6). Top-Level fuer multiprocessing."""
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
    """Zeilen 7 bis 12."""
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
                crit.add((d, l // SLOT_LEN - 1))       # letzter Slot der Schicht
    return crit


def write_outputs(outdir, prep, plan, insts, results, history, prm):
    os.makedirs(outdir, exist_ok=True)
    jobs_frame(prep).to_csv(os.path.join(outdir, "jobs.csv"), index=False)
    pd.DataFrame(prep.r, index=DAYS).to_csv(os.path.join(outdir, "bedarf_r_final.csv"))
    prep.nodes.to_csv(os.path.join(outdir, "knoten_adressen.csv"), index=False)

    # Schichtplan Kraft x Tag
    tab = pd.DataFrame("frei", index=[f"Kraft {k + 1}" for k in range(prm.shift.n_nurses)], columns=DAYS)
    for d in range(7):
        for k, s in plan.shift_of[d].items():
            tab.iat[k, d] = s
    tab.to_csv(os.path.join(outdir, "schichtplan.csv"))

    rows, kpis = [], {}
    for inst in insts:
        d, res = inst.day, results[inst.day]
        for k_loc, route in res.routes.items() if isinstance(res.routes, dict) else enumerate(res.routes):
            k = inst.nurse_ids[k_loc]
            for pos, (j, s) in enumerate(route):
                job = inst.jobs[j]
                rows.append({
                    "tag": DAYS[d], "kraft": k + 1, "schicht": plan.shift_of[d][k],
                    "modus": "car" if res.mu[k_loc] == CAR else "walk", "pos": pos + 1,
                    "job": job.jid, "patient": job.patient, "slot": job.slot, "q": job.q,
                    "fenster": f"{hhmm(job.a)}-{hhmm(job.b)}", "start": hhmm(s),
                    "ende": hhmm(s + job.p), "dauer": job.p, "verspaetung": res.tard.get((j, k_loc), 0.0),
                })
        kp = dict(res.kpi)
        kp = {key: ({str(a + 1): b for a, b in v.items()} if isinstance(v, dict) and key != "moves" else v)
              for key, v in kp.items()}
        if "car_nurses" in kp:
            kp["car_nurses"] = [k + 1 for k in kp["car_nurses"]]
        kpis[DAYS[d]] = kp
    pd.DataFrame(rows).to_csv(os.path.join(outdir, "touren.csv"), index=False)

    summary = {
        "unterdeckung_U": plan.U,
        "schichtmodell_status": plan.status,
        "solver": plan.solver,
        "schichtmodell_log": plan.log,
        "iterationen": history,
        "woche": {
            "reisezeit": sum(k.get("travel_total", 0) for k in kpis.values()),
            "verspaetung_summe": sum(k.get("tard_sum", 0) for k in kpis.values()),
            "verspaetung_max": max(k.get("tard_max", 0) for k in kpis.values()),
            "ueberstunden": sum(k.get("OT_total", 0) for k in kpis.values()),
            "kritische_jobs": sum(k.get("n_critical", 0) for k in kpis.values()),
        },
        "tage": kpis,
    }
    with open(os.path.join(outdir, "kpis.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False, default=float)
    return summary


def main(xlsx=DEFAULT_XLSX, prm: Params | None = None, outdir=os.path.join(HERE, "ergebnisse")):
    prm = prm or Params()
    t0 = time.time()
    print("Schritt 0: Datenaufbereitung ...")
    prep = prepare(xlsx, prm.data, prm.shift.n_nurses, prm.sa.V, prm.shift.n_max)
    print(f"  Jobs je Tag: " + ", ".join(f"{DAYS[d]} {len(J)}" for d, J in prep.jobs.items()))
    print(f"  tau_bar = {prep.tau_bar:.1f} min")

    history = []
    for it in range(1, prm.main.max_iter + 1):
        print(f"\nIteration {it}")
        plan = solve_shifts(prep.r, prm.shift)                                         # Schritt 1
        print(f"  Schritt 1 ({plan.solver}): {plan.status}, Unterdeckung U = {plan.U:.0f} Slots, "
              f"Kraefte je Tag {[len(plan.K[d]) for d in range(7)]}")
        insts, results = solve_week(prep, plan, prm, it)                               # Schritt 2
        for d in range(7):
            k = results[d].kpi
            print(f"  {DAYS[d]}: f={results[d].cost:7.1f}  Reise={k.get('travel_total', 0):4.0f}  "
                  f"Versp.Summe={k.get('tard_sum', 0):5.0f}  Versp.max={k.get('tard_max', 0):4.0f}  "
                  f"OT={k.get('OT_total', 0):4.0f}  kritisch={k.get('n_critical', 0)}")
        crit = critical_slots(insts, results, plan, prm)                               # Schritt 3
        history.append({"iter": it, "U": plan.U, "kritische_slots": len(crit),
                        "kosten": {DAYS[d]: results[d].cost for d in range(7)}})
        if not crit:
            print("  keine kritischen Slots, Stopp")
            break
        if it < prm.main.max_iter:
            for d, t in crit:
                prep.r[d, t] += 1
            print(f"  {len(crit)} kritische Slots, r[d,t] erhoeht")

    summary = write_outputs(outdir, prep, plan, insts, results, history, prm)
    print(f"\nWoche: {summary['woche']}")
    print(f"Ergebnisse in {outdir}  ({time.time() - t0:.0f} s)")
    return prep, plan, results, summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="APOIO SAD: Schicht- und Tourenplanung")
    ap.add_argument("--xlsx", default=DEFAULT_XLSX)
    ap.add_argument("--out", default=os.path.join(HERE, "ergebnisse"))
    ap.add_argument("--iters", type=int, help="SA-Iterationen I je Lauf (A19: 10^6)")
    ap.add_argument("--runs", type=int, help="SA-Laeufe je Tag (Ceschia: 10)")
    ap.add_argument("--max-iter", type=int, help="Rueckkopplungs-Iterationen (1 = ohne)")
    ap.add_argument("--workers", type=int, help="Prozesse fuer parallele Tage")
    ap.add_argument("--beta", type=float, help="Puffer Personalbedarf (A18)")
    ap.add_argument("--solver", choices=["auto", "gurobi", "cbc", "highs"], help="MILP-Solver fuer Schritt 1")
    ap.add_argument("--no-n4", action="store_true", help="Wochenend-Restriktion (N4) abschalten")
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
