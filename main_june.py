"""Challenge 2: extend the weekly plan to a monthly plan for June 2026.

Usage (in the folder "PoL Code Test", after main.py has written the weekly plan to ./results/):
    python main_june.py                         # disruptions from events_june.csv, 3 SA runs per repaired day
    python main_june.py --runs 1                # quick test

Idea: every date of June uses the weekly plan of its weekday (routes.csv, shift_plan.csv). On a date with
disruptions the plan of that day is adapted (caregiver out, visit removed, ...) and repaired with the SA of
step 2, starting from the weekly plan and with a penalty for every deviation from it, so that as little as
possible changes. Results are written to ./results/june/.

Assumptions added for challenge 2 (parameters in config_june.py):
  J1  Stability penalty: w_chg per visit made by another caregiver than in the weekly plan, w_dev per minute
      a visit starts more than dev_tol (15 min) earlier or later than in the weekly plan (step2_sa_june.py).
  J2  Calendar: the real dates of June 2026 (starts on a Monday, 30 days); each date uses the weekly plan
      of its weekday. Public holidays are ignored, the patient base is the one of the weekly plan
      (patients who only started in May may be missing).
  J3  One repair per disturbed day, with the SA iterations I of config.py.
  J4  The shift plan stays fixed: an absent caregiver is not replaced and nobody is called in.
  J5  A change of condition (q = 1 -> 2) lasts until the end of the month. From its date on, the weekly plan
      of every weekday is repaired once and becomes the new reference for the following weeks.
  J6  Vehicles: after an absence, a free car goes to the walker who profits most; after a breakdown, the car
      is taken from the driver who loses least. Riders of a driver without a car walk.
  J7  Medical appointment at time T: a caregiver with a car arrives at the patient 30 min before T, drives
      him to the doctor and back (30 min there, 1 h appointment, 30 min back), i.e. a new 2-hour job at the
      patient's home with the fixed window [T - 30, T + 90]. Regular visits of the patient whose window
      overlaps these 2 hours are dropped that day. A caregiver without a car and every minute of delay cost
      w_appt (config_june.py).
"""
from __future__ import annotations

import argparse
import calendar
import dataclasses
import datetime as dt
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

from config import DAYS, HORIZON, SHIFTS
from config_june import ParamsJune
from main import DEFAULT_XLSX, HERE, RESULTS, core_teams, hhmm
from step0_data import prepare
from step0_data import Job
from step2_sa_june import APPOINTMENT, CAR, WALK, DayInstance, decode, evaluate, simulated_annealing

TYPES = ("absence", "appointment", "cancel", "condition", "breakdown")
COLUMNS = ["date", "type", "target", "time"]
EVENTS_HEADER = """\
# Disruptions for main_june.py: one row per event. Lines starting with # are ignored.
#
# date    day of the event, YYYY-MM-DD (June 2026)
# type    absence      caregiver cannot work that day
#         appointment  patient has a medical appointment; a caregiver with a car takes him there and back
#                      (from 30 min before to 90 min after the appointment time, a 2-hour job)
#         cancel       patient cancels all visits of that day
#         condition    patient needs two caregivers from this day on (until the end of the month)
#         breakdown    one vehicle is in the garage that day
# target  absence: caregiver number 1-10 | appointment, cancel, condition: patient number | breakdown: empty
# time    appointment: time of the appointment, HH:MM in quarter hours, between 08:30 and 18:30
#
# Every event lasts one day (except condition). Several days or vehicles = one row per day or vehicle.
#
"""


# ------------------------------------------------------------------ Events
def month_dates(jp) -> list[dt.date]:
    n = calendar.monthrange(jp.year, jp.month)[1]
    return [dt.date(jp.year, jp.month, i) for i in range(1, n + 1)]


def week_of_month(d: dt.date) -> int:
    return (d.day - 1 + d.replace(day=1).weekday()) // 7 + 1


def read_events(path: str, dates: list[dt.date]) -> pd.DataFrame:
    ev = pd.read_csv(path, comment="#", dtype=str, skipinitialspace=True).fillna("")
    ev.columns = [c.strip() for c in ev.columns]
    missing = [c for c in COLUMNS if c not in ev.columns]
    if missing:
        raise ValueError(f"{path}: columns missing: {missing}")
    ev = ev[COLUMNS].apply(lambda c: c.str.strip())
    ev = ev[ev["date"] != ""].reset_index(drop=True)
    for i, r in ev.iterrows():
        where = f"{path}, event {i + 1} ({r['date']} {r['type']})"
        if r["type"] not in TYPES:
            raise ValueError(f"{where}: unknown type, allowed: {', '.join(TYPES)}")
        try:
            day = dt.date.fromisoformat(r["date"])
        except ValueError:
            raise ValueError(f"{where}: date must be YYYY-MM-DD") from None
        if day not in dates:
            raise ValueError(f"{where}: date is not in the planning month")
        if r["type"] != "breakdown" and not r["target"].isdigit():
            raise ValueError(f"{where}: target must be a caregiver or patient number")
        if r["type"] == "appointment":
            try:
                t = minutes(r["time"])
            except ValueError:
                raise ValueError(f"{where}: time must be HH:MM") from None
            if t % 15 or t < 30 or t > HORIZON - 90:
                raise ValueError(f"{where}: time must be a quarter hour between 08:30 and 18:30")
    return ev


def write_events(ev: pd.DataFrame, path: str):
    with open(path, "w", encoding="utf-8") as f:
        f.write(EVENTS_HEADER)
        ev[COLUMNS].to_csv(f, index=False)


# ------------------------------------------------------------- Weekly plan
def build_inst(d, jobs, K, shift_of_d, prep, V, pools=None) -> DayInstance:
    e = [SHIFTS[shift_of_d[k]][0] for k in K]
    l = [SHIFTS[shift_of_d[k]][1] for k in K]
    inst = DayInstance.build(d, jobs, K, e, l, prep.tau_car, prep.tau_walk, V, prep.tau_drive)
    if pools:
        inst.set_pools(pools)                    # I13: same core teams as in the weekly plan
    return inst


def minutes(hm: str) -> int:
    h, m = hm.split(":")
    return int(h) * 60 + int(m) - 480


def load_week(prep, prm, resdir):
    """Reads the weekly plan of challenge 1 (shift_plan.csv, routes.csv) back into (instance, solution) per day."""
    try:
        shifts = pd.read_csv(os.path.join(resdir, "shift_plan.csv"), index_col=0)
        routes = pd.read_csv(os.path.join(resdir, "routes.csv"))
    except FileNotFoundError:
        raise SystemExit(f"weekly plan not found in {resdir}: run main.py first") from None
    shift_of = {d: {k: shifts.iat[k, d] for k in range(len(shifts)) if shifts.iat[k, d] in SHIFTS}
                for d in range(7)}
    week = {}
    for d in range(7):
        K = sorted(shift_of[d])
        inst = build_inst(d, prep.jobs[d], K, shift_of[d], prep, prm.sa.V)
        idx = {j.jid: i for i, j in enumerate(inst.jobs)}
        loc = {g: k for k, g in enumerate(K)}
        n, m = len(inst.jobs), len(K)
        theta, start = [[] for _ in range(n)], [0] * n
        mu, ride = [WALK] * m, [-1] * m
        for r in routes[routes["day"] == DAYS[d]].itertuples():
            i = idx.get(r.job)
            if i is None or inst.jobs[i].patient != r.patient or (r.caregiver - 1) not in loc:
                raise SystemExit(f"{resdir}/routes.csv does not match the current data (job {r.job}, {DAYS[d]}): "
                                 "run main.py again")
            k = loc[r.caregiver - 1]
            theta[i].append(k)
            start[i] = minutes(r.start)
            if r.mode == "car":
                mu[k] = CAR
            if not pd.isna(r.ride_with):
                ride[k] = loc[int(r.ride_with) - 1]
        if any(len(theta[i]) != inst.jobs[i].q for i in range(n)):
            raise SystemExit(f"{resdir}/routes.csv: not every job of {DAYS[d]} is planned: run main.py again")
        Pi = sorted(range(n), key=lambda i: start[i])        # each route keeps its order
        week[d] = (inst, (Pi, [tuple(t) for t in theta], mu, ride))
    return shift_of, week


def reference(inst, res) -> dict:
    """{jid: (set of global caregivers, start)} of a solved day, the reference for J1."""
    ref = {}
    for k, route in enumerate(res.routes):
        for j, s in route:
            cg, _ = ref.get(inst.jobs[j].jid, (set(), s))
            cg.add(inst.nurse_ids[k])
            ref[inst.jobs[j].jid] = (cg, s)
    return ref


def solution(res):
    return res.Pi, res.Theta, res.mu, res.ride


# -------------------------------------------------------------- Adapting
def adapt(old_inst, old_sol, inst, prm):
    """Maps a solution onto a changed instance (fewer jobs or caregivers, other q or V), J6.
    Missing caregivers of a job and cars are filled greedily (cheapest decode)."""
    Pi, Th, mu, ride = old_sol
    idx = {j.jid: i for i, j in enumerate(inst.jobs)}
    loc = {g: k for k, g in enumerate(inst.nurse_ids)}
    n, m = len(inst.jobs), len(inst.nurse_ids)
    nPi = [idx[old_inst.jobs[j].jid] for j in Pi if old_inst.jobs[j].jid in idx]
    old_jids = {j.jid for j in old_inst.jobs}
    for i, jb in enumerate(inst.jobs):                   # new jobs (appointments, J7): by their window start
        if jb.jid not in old_jids:
            at = next((x for x, k in enumerate(nPi) if inst.base and inst.base[k] and inst.base[k][1] > jb.a),
                      len(nPi))
            nPi.insert(at, i)
    nTh = [[] for _ in range(n)]
    for j_old, th in enumerate(Th):
        i = idx.get(old_inst.jobs[j_old].jid)
        if i is not None:
            nTh[i] = [loc[old_inst.nurse_ids[c]] for c in th if old_inst.nurse_ids[c] in loc]
    nmu, nride = [WALK] * m, [-1] * m
    for k_old, g in enumerate(old_inst.nurse_ids):
        if g in loc:
            nmu[loc[g]] = mu[k_old]
            drv = old_inst.nurse_ids[ride[k_old]] if ride[k_old] >= 0 else None
            nride[loc[g]] = loc.get(drv, -1)
    cost = lambda th, mu_, ride_: decode(inst, nPi, th, mu_, ride_, prm)[0]

    # caregivers: jobs that lost a caregiver (absence) or need a second one (condition) get the cheapest
    # eligible caregiver; while one slot is chosen, the others are filled provisionally
    def fill(cur, i):
        out = list(cur)
        for k in inst.elig[i] + list(range(m)):
            if len(out) >= inst.jobs[i].q:
                break
            if k not in out:
                out.append(k)
        return tuple(out)
    Th_t = [fill(nTh[i], i) for i in range(n)]
    for i in range(n):
        cur = nTh[i]
        while len(cur) < inst.jobs[i].q:
            cands = [k for k in inst.elig[i] if k not in cur] or [k for k in range(m) if k not in cur]
            trial = lambda k: cost(Th_t[:i] + [fill(cur + [k], i)] + Th_t[i + 1:], nmu, nride)
            cur = cur + [min(cands, key=trial)]
        Th_t[i] = tuple(cur)

    # cars: as many as there are vehicles (V), J6
    def set_mode(k, mode, mu_, ride_):
        mu_, ride_ = mu_[:], ride_[:]
        mu_[k] = mode
        if mode == WALK:
            ride_ = [-1 if d == k else d for d in ride_]
        else:
            ride_[k] = -1
        return mu_, ride_
    while sum(x == CAR for x in nmu) > inst.V:
        k = min((k for k in range(m) if nmu[k] == CAR), key=lambda k: cost(Th_t, *set_mode(k, WALK, nmu, nride)))
        nmu, nride = set_mode(k, WALK, nmu, nride)
    while sum(x == CAR for x in nmu) < min(inst.V, m):
        k = min((k for k in range(m) if nmu[k] == WALK), key=lambda k: cost(Th_t, *set_mode(k, CAR, nmu, nride)))
        nmu, nride = set_mode(k, CAR, nmu, nride)
    return nPi, Th_t, nmu, nride


def _repair(args):
    """One repair task (top level for multiprocessing): returns (key, inst, Result)."""
    key, inst, warm, sa, runs, t0_scale, seed = args
    best = evaluate(inst, warm, sa)
    if not inst.jobs:
        return key, inst, best
    for r in range(runs):                      # J1: warm start from the weekly plan, stability penalty (inst.base)
        res = simulated_annealing(inst, sa, seed=seed + r, init=warm, t0_scale=t0_scale)
        if res.cost < best.cost:
            best = res
    return key, inst, best


def run_tasks(tasks, workers):
    if workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(min(workers, len(tasks))) as ex:
            return list(ex.map(_repair, tasks))
    return list(map(_repair, tasks))


# ------------------------------------------------------------------- Main
def main(prm: ParamsJune | None = None):
    prm = prm or ParamsJune()
    jp, sa = prm.june, prm.sa
    t0 = time.time()
    resdir = RESULTS
    outdir = os.path.join(resdir, calendar.month_name[jp.month].lower())
    os.makedirs(outdir, exist_ok=True)
    dates = month_dates(jp)
    print(f"Planning month {calendar.month_name[jp.month]} {jp.year}: {len(dates)} days")

    prep = prepare(DEFAULT_XLSX, prm.data, prm.shift.n_nurses, sa.V, prm.shift.n_max)
    shift_of, week = load_week(prep, prm, resdir)
    orig = {d: evaluate(inst, sol, sa) for d, (inst, sol) in week.items()}
    # I13: core teams of the weekly plan, so that a repair is judged by the same objective as the weekly plan
    pools = core_teams([week[d][0] for d in range(7)], orig, sa.cont_pool) if sa.w_cont > 0 else {}
    for d, (inst, sol) in week.items():
        inst.set_pools(pools)
        orig[d] = evaluate(inst, sol, sa)

    events = os.path.join(HERE, "events_june.csv")
    ev = read_events(events, dates)
    print(f"  {len(ev)} events from {events}")

    by_date = {day: [] for day in dates}
    for r in ev.to_dict("records"):
        by_date[dt.date.fromisoformat(r["date"])].append(r)

    # J5: changes of condition update the weekly plan from their date on (sequential, planned)
    cur = {d: (inst, sol, reference(inst, orig[d])) for d, (inst, sol) in week.items()}
    base_of, doubled, active, conds_of = {}, set(), [], {}
    for day in dates:
        conds = [r for r in by_date[day] if r["type"] == "condition"]
        if conds:
            for r in conds:
                doubled.add(int(r["target"]))
                active.append(f"condition {r['target']} since {day:%m-%d}")
            tasks = []
            for d, (inst, sol, ref) in cur.items():
                jobs = [dataclasses.replace(j, q=2 if j.patient in doubled else j.q) for j in inst.jobs]
                if all(a.q == b.q for a, b in zip(jobs, inst.jobs)):
                    continue
                new = build_inst(d, jobs, inst.nurse_ids, shift_of[d], prep, inst.V, pools)
                new.set_base(ref)
                tasks.append((d, new, adapt(inst, sol, new, sa), sa, jp.runs, jp.t0_scale,
                              7000 + day.day * 10))
            for d, new, res in run_tasks(tasks, prm.main.workers):
                new.base = []
                cur[d] = (new, solution(res), reference(new, res))
            print(f"  {day}: weekly plan updated for {[DAYS[t[0]] for t in tasks]} (condition)")
        base_of[day] = {d: v for d, v in cur.items()}
        conds_of[day] = list(active)

    # daily repairs (independent of each other, in parallel)
    tasks, notes = [], {}
    node_of = dict(zip(prep.nodes["patient"], prep.nodes["node"]))
    next_jid = 100_000                    # ids of appointment jobs, far above the regular job ids
    for day in dates:
        evs = [r for r in by_date[day] if r["type"] != "condition"]
        if not evs:
            continue
        d = day.weekday()
        inst, sol, ref = base_of[day][d]
        absent = {int(r["target"]) - 1 for r in evs if r["type"] == "absence"}
        drop = {int(r["target"]) for r in evs if r["type"] == "cancel"}
        appts = [(int(r["target"]), minutes(r["time"])) for r in evs if r["type"] == "appointment"]
        cars_out = sum(r["type"] == "breakdown" for r in evs)
        miss = [f"caregiver {g + 1} not on duty" for g in absent if g not in inst.nurse_ids]
        miss += [f"patient {p} has no visit" for p in drop if not any(j.patient == p for j in inst.jobs)]
        notes[day] = miss
        jobs = [j for j in inst.jobs if j.patient not in drop
                and not any(j.patient == p and j.a < t + 90 and j.b > t - 30 for p, t in appts)]
        for p, t in appts:                                                       # J7: new 2-hour job
            if p not in node_of:
                miss.append(f"patient {p} unknown")
                continue
            jobs.append(Job(next_jid, p, d, APPOINTMENT, node_of[p], t - 30, t + 90, 120, 1))
            next_jid += 1
        K = [g for g in inst.nurse_ids if g not in absent]
        new = build_inst(d, jobs, K, shift_of[d], prep, max(0, sa.V - cars_out), pools)
        new.set_base(ref)
        tasks.append((day, new, adapt(inst, sol, new, sa), sa, jp.runs, jp.t0_scale,
                      10_000 + day.day * 10))
    print(f"  repairing {len(tasks)} disturbed days ...")
    repaired = {day: (new, res) for day, new, res in run_tasks(tasks, prm.main.workers)}

    # outputs
    route_rows, days_kpi = [], {}
    plan_tab = pd.DataFrame("off", index=[f"Caregiver {k + 1}" for k in range(prm.shift.n_nurses)],
                            columns=[f"{day:%m-%d} {DAYS[day.weekday()][:2]}" for day in dates])
    keys = ("travel_total", "tard_sum", "OT_total", "wait_total", "walk_excess")
    month, month_base = dict.fromkeys(keys, 0.0), dict.fromkeys(keys, 0.0)
    month["tard_max"] = month_base["tard_max"] = 0.0
    for day in dates:
        d = day.weekday()
        if day in repaired:
            inst, res = repaired[day]
            inst.base = []
            res = evaluate(inst, solution(res), sa)          # KPIs without the stability penalty
        else:
            inst, sol, _ = base_of[day][d]
            res = evaluate(inst, sol, sa)
        evs = by_date[day]
        etxt = "; ".join([f"{r['type']} {r['target']}{' ' + r['time'] if r['time'] else ''}".strip()
                          for r in evs if r["type"] != "condition"] + conds_of[day])
        for k_loc, route in enumerate(res.routes):
            g = inst.nurse_ids[k_loc]
            drv = res.ride[k_loc] if res.ride else -1
            for pos, (j, s) in enumerate(route):
                jb = inst.jobs[j]
                route_rows.append({
                    "date": str(day), "week": week_of_month(day), "day": DAYS[d], "caregiver": g + 1,
                    "shift": shift_of[d][g], "mode": "car" if res.mu[k_loc] == CAR else "walk",
                    "ride_with": inst.nurse_ids[drv] + 1 if drv >= 0 else None, "pos": pos + 1,
                    "job": jb.jid, "patient": jb.patient, "slot": jb.slot, "q": jb.q,
                    "window": f"{hhmm(jb.a)}-{hhmm(jb.b)}", "start": hhmm(s), "end": hhmm(s + jb.p),
                    "duration": jb.p, "tardiness": res.tard.get((j, k_loc), 0.0),
                })
        col = plan_tab.columns[day.day - 1]
        for g, s in shift_of[d].items():
            plan_tab.at[f"Caregiver {g + 1}", col] = s if g in inst.nurse_ids else "absent"
        k, kb = res.kpi, orig[d].kpi
        for x in keys:
            month[x] += k.get(x, 0)
            month_base[x] += kb.get(x, 0)
        month["tard_max"] = max(month["tard_max"], k.get("tard_max", 0))
        month_base["tard_max"] = max(month_base["tard_max"], kb.get("tard_max", 0))
        days_kpi[str(day)] = {
            "weekday": DAYS[d], "week": week_of_month(day), "events": etxt, "notes": notes.get(day, []),
            "repaired": day in repaired, "cars": inst.V,
            **{x: k.get(x, 0) for x in keys + ("tard_max",)},
            "vs_weekly_plan": {x: round(k.get(x, 0) - kb.get(x, 0), 2) for x in keys + ("tard_max",)},
        }

    routes = pd.DataFrame(route_rows)
    routes["ride_with"] = routes["ride_with"].astype("Int64")
    routes.to_csv(os.path.join(outdir, "june_routes.csv"), index=False)
    plan_tab.to_csv(os.path.join(outdir, "june_shift_plan.csv"))
    summary = {
        "planning_month": f"{jp.year}-{jp.month:02d}", "events": len(ev),
        "disturbed_days": len(repaired),
        "month": {x: round(v, 2) for x, v in month.items()},
        "weekly_plan_every_day": {x: round(v, 2) for x, v in month_base.items()},
        "params": {"w_cont": sa.w_cont, "w_chg": sa.w_chg, "w_dev": sa.w_dev, "dev_tol": sa.dev_tol, "I": sa.I,
                   "runs": jp.runs, "t0_scale": jp.t0_scale},
        "days": days_kpi,
    }
    with open(os.path.join(outdir, "june_kpis.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False, default=float)
    print(f"Month: {summary['month']}")
    print(f"Weekly plan on every day (no disruptions): {summary['weekly_plan_every_day']}")
    print(f"Results in {outdir}  ({time.time() - t0:.0f} s)")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="APOIO SAD: monthly plan for June with disruptions")
    ap.add_argument("--runs", type=int, help="SA runs per repaired day (default 3)")
    a = ap.parse_args()
    P = ParamsJune()
    if a.runs: P.june.runs = a.runs
    main(P)
