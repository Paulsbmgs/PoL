"""Step 2 for challenge 2 (June): copy of step2_sa.py plus a stability penalty (J1).

Only differences to step2_sa.py: DayInstance.set_base stores a reference plan (the weekly plan), and
decode adds  w_chg * (visits by a caregiver who did not make this visit in the reference)
           + w_dev * (minutes a visit starts more than dev_tol earlier or later than in the reference)
           + w_appt * (appointments taken without a car + minutes the caregiver arrives late for one, J7).
The weights come from config_june.SAParamsJune; without a reference (base empty) nothing changes.

Daily route planning with multi-neighborhood SA following Ceschia et al. (2024).

Solution = (Pi, Theta, mu, ride):
  Pi    list of job indices 0..n-1 (global order)
  Theta list, Theta[j] = (c1,) or (c1, c2), entries are caregiver indices 0..m-1
  mu    list, mu[k] = 0 (car) or 1 (walk)
  ride  list, ride[k] = driver of walker k (car sharing, I10) or -1
Within a day, caregivers are numbered locally 0..m-1; nurse_ids maps them
to the global number from step 1.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

from config import SAParams
from step0_data import Job

CAR, WALK = 0, 1
APPOINTMENT = "appointment"   # slot of a medical appointment job (J7): needs a caregiver with a car


@dataclass
class DayInstance:
    day: int
    jobs: list[Job]
    nurse_ids: list[int]        # global caregiver no. per local index
    e: list[int]
    l: list[int]
    tau: tuple                  # (tau_car, tau_walk) as nested lists (faster than numpy indexing)
    V: int
    elig: list[list[int]] = field(default_factory=list)
    critical: list[bool] = field(default_factory=list)
    drive: list = field(default_factory=list)   # pure driving time without parking (I10)
    pref: list = field(default_factory=list)    # I13: per job the local caregivers of the patient's core team
    base: list = field(default_factory=list)    # J1: per job (local caregivers in the reference, reference start)

    @classmethod
    def build(cls, day, jobs, nurse_ids, e, l, tau_car, tau_walk, V, tau_drive=None):
        inst = cls(day, jobs, nurse_ids, e, l, (tau_car.tolist(), tau_walk.tolist()), V)
        inst.drive = (tau_drive if tau_drive is not None else tau_car).tolist()
        m = len(nurse_ids)
        for j in jobs:
            # A15: k is eligible for j if e_k <= b_j - p_j (latest start) and a_j + p_j <= l_k
            el = [k for k in range(m) if e[k] <= j.b - j.p and j.a + j.p <= l[k]]
            crit = len(el) < j.q
            if crit:                                     # INITIAL line 3: signal for step 3
                el = list(range(m))
            inst.elig.append(el)
            inst.critical.append(crit)
        return inst

    def set_pools(self, pools: dict):
        """I13: pools = {patient: set of global caregiver ids}; empty dict disables the penalty."""
        loc = {g: k for k, g in enumerate(self.nurse_ids)}
        self.pref = [frozenset(loc[g] for g in pools.get(j.patient, ()) if g in loc) for j in self.jobs] \
            if pools else []

    def set_base(self, ref: dict):
        """J1: ref = {jid: (set of global caregiver ids, start)} of the reference plan; {} disables the penalty.
        Jobs that are not in the reference (cannot happen in June) get no penalty."""
        loc = {g: k for k, g in enumerate(self.nurse_ids)}
        self.base = [(frozenset(loc[g] for g in ref[j.jid][0] if g in loc), ref[j.jid][1])
                     if j.jid in ref else None for j in self.jobs] if ref else []


@dataclass
class Result:
    cost: float
    Pi: list
    Theta: list
    mu: list
    routes: list          # routes[k] = [(job_idx, start), ...] of local caregiver k
    kpi: dict
    tard: dict            # (job_idx, k) -> tardiness
    OT: list
    ride: list = field(default_factory=list)


# ----------------------------------------------------------------- 2a DECODE
def _drop_off(inst, Pi, Theta, ride, time, pos, TT, prm):
    """I10, start of shift: each driver takes his riders from the depot to their first patient
    (in the order of their first job in Pi), then starts his own route from the last drop point.
    Riders without jobs stay at home. Returns {driver: [riders]}."""
    first = {}
    for i, j in enumerate(Pi):
        for c in Theta[j]:
            if c not in first:
                first[c] = (i, inst.jobs[j].loc)
    groups = {}
    for r, d in enumerate(ride):
        if d >= 0 and r in first:
            groups.setdefault(d, []).append(r)
    drive = inst.drive
    for d, rs in groups.items():
        rs.sort(key=lambda r: first[r][0])
        t, p = inst.e[d], 0
        for r in rs:
            loc = first[r][1]
            if loc != p:
                t += drive[p][loc] + prm.drop_time
                p = loc
            TT[r] += t - inst.e[r]                     # time in the car
            time[r], pos[r] = t, loc
        TT[d] += t - inst.e[d]
        time[d], pos[d] = t, p
    return groups


def _pick_up(inst, d, rs, time, pos, TT, ret, OT, W, prm):
    """I10, end of shift: the driver collects his riders (in the order they finish, waiting if
    needed) and drives everyone back to the depot. Sets ret, OT and travel time for the group;
    adds the waiting time of driver and riders to W (I12)."""
    drive, car = inst.drive, inst.tau[CAR]
    t, p = time[d], pos[d]
    pick = {}
    for r in sorted(rs, key=lambda r: time[r]):
        if pos[r] != p:
            t += drive[p][pos[r]] + prm.drop_time
            TT[d] += drive[p][pos[r]] + prm.drop_time
            p = pos[r]
        if time[r] > t:                                  # driver waits for the rider
            W[d] += time[r] - t
            t = time[r]
        else:                                            # rider waits for the driver
            W[r] += t - time[r]
        pick[r] = t
    back = car[p][0]
    t += back
    TT[d] += back
    for k in [d] + rs:
        if k != d:
            TT[k] += t - pick[k]
        ret[k] = t
        OT[k] = max(0.0, t - inst.l[k])


def decode(inst: DayInstance, Pi, Theta, mu, ride, prm: SAParams, full: bool = False):
    """Scheduling procedure (FUNCTION DECODE). full=True additionally returns routes and KPIs."""
    jobs, tau = inst.jobs, inst.tau
    m = len(inst.e)
    time = list(inst.e)
    pos = [0] * m
    TT = [0] * m
    tmat = [tau[mu[k]] for k in range(m)]
    groups = _drop_off(inst, Pi, Theta, ride, time, pos, TT, prm) if any(r >= 0 for r in ride) else {}
    sum_t = 0.0
    max_t = 0.0
    walk_ex = 0.0                                        # I11: walking minutes above max_walk
    mw = prm.max_walk
    wait = [0.0] * m                                     # I12: idle time within the route
    pref = inst.pref                                     # I13: core team per job (empty = disabled)
    foreign = 0
    base = inst.base                                     # J1: reference plan (empty = disabled)
    tol = prm.dev_tol
    changed = 0                                          # J1: visits by a caregiver not in the reference
    appt = 0.0                                           # J7: appointments without a car + minutes late
    dev = 0.0                                            # J1: start deviation beyond dev_tol
    routes = [[] for _ in range(m)] if full else None
    tard = {} if full else None
    for j in Pi:
        jb = jobs[j]
        th = Theta[j]
        c1 = th[0]
        loc = jb.loc
        d1 = tmat[c1][pos[c1]][loc]
        arr1 = time[c1] + d1
        s1 = arr1 if arr1 > jb.a else jb.a
        if jb.q == 2:
            c2 = th[1]
            d2 = tmat[c2][pos[c2]][loc]
            arr2 = time[c2] + d2
            s1 = max(s1, arr2)                          # double visit: both start together, the earlier one waits
            pairs = ((c1, s1, d1, arr1), (c2, s1, d2, arr2))
        else:
            pairs = ((c1, s1, d1, arr1),)
        if base and base[j] is not None:                # J1: compare with the reference plan
            ref_cg, ref_s = base[j]
            for c, _, _, _ in pairs:
                if c not in ref_cg:
                    changed += 1
            ds = abs(s1 - ref_s) - tol
            if ds > 0:
                dev += ds
        if jb.slot == APPOINTMENT:                      # J7: car needed, start exactly at a_j
            appt += (mu[c1] != CAR) + (s1 - jb.a)
        for c, s, dd, arr in pairs:
            if pref and c not in pref[j]:
                foreign += 1                            # I13: visit by a non-core caregiver
            TT[c] += dd
            if dd > mw and mu[c] == WALK:
                walk_ex += dd - mw
            td = s + jb.p - jb.b                        # I8: visit must END by b_j
            if td > 0:
                sum_t += td
                if td > max_t:
                    max_t = td
            time[c] = s + jb.p
            pos[c] = loc
            if s > arr:
                wait[c] += s - arr                      # I12: early arrival or waiting for the partner
            if full:
                routes[c].append((j, s))
                tard[(j, c)] = max(0.0, td)
    OT = [0.0] * m
    ret = [0.0] * m
    in_group = set()
    for d, rs in groups.items():                         # I10: shared return trip
        _pick_up(inst, d, rs, time, pos, TT, ret, OT, wait, prm)
        in_group.update([d, *rs])
    for k in range(m):                                   # return trip to the depot
        if k in in_group:
            continue
        if pos[k] == 0 and time[k] == inst.e[k]:
            ret[k] = inst.e[k]                           # empty route
            continue
        back = tmat[k][pos[k]][0]
        TT[k] += back
        if back > mw and mu[k] == WALK:
            walk_ex += back - mw
        ret[k] = time[k] + back
        OT[k] = max(0.0, ret[k] - inst.l[k])
    wait_sum = sum(wait)
    cost = (prm.w1 * sum(TT) + prm.w2 * sum_t + prm.w3 * max_t + prm.w4 * sum(OT)
            + prm.w_walk * walk_ex + prm.w_wait * wait_sum + prm.w_cont * foreign
            + prm.w_chg * changed + prm.w_dev * dev + prm.w_appt * appt)    # J1, J7
    if not full:
        return cost, None
    kpi = {
        "cost": cost,
        "travel_total": sum(TT),
        "tard_sum": sum_t,
        "tard_max": max_t,
        "OT_total": sum(OT),
        "walk_excess": walk_ex,
        "wait_total": wait_sum,
        "foreign_visits": foreign if pref else None,
        "changed_visits": changed if base else None,                        # J1
        "start_dev": dev if base else None,                                 # J1
        "stability_cost": prm.w_chg * changed + prm.w_dev * dev,            # J1
        "appointment_violations": appt,                                     # J7
        "caregiver_visits": sum(jb.q for jb in jobs),
        "n_jobs": len(jobs),
        "n_nurses": m,
        "n_critical": sum(inst.critical),
    }
    return cost, {"routes": routes, "tard": tard, "OT": OT, "kpi": kpi, "TT": TT}


# ---------------------------------------------------------------- 2b INITIAL
def initial(inst: DayInstance, prm: SAParams, rng: random.Random):
    n, m = len(inst.jobs), len(inst.e)
    Pi = list(range(n))
    rng.shuffle(Pi)
    Theta = [tuple(rng.sample(inst.elig[j], inst.jobs[j].q)) for j in range(n)]
    cars = set(rng.sample(range(m), min(inst.V, m)))
    mu = [CAR if k in cars else WALK for k in range(m)]
    return Pi, Theta, mu, [-1] * m                       # no car sharing at the start


# ------------------------------------------------------------ 2c RANDOM_MOVE
def _route_of(inst, Pi, Theta, k):
    return [j for j in Pi if k in Theta[j]]


def random_move(inst: DayInstance, sol, prm: SAParams, rng: random.Random, max_tries: int = 20):
    """Returns a neighboring solution (new lists), or None if no valid move was found."""
    Pi, Theta, mu, ride = sol
    n, m = len(Pi), len(mu)
    jobs, elig = inst.jobs, inst.elig
    for _ in range(max_tries):
        z = rng.random()
        if z < prm.sigma_SP:                                            # SwapPatients
            j1, j2 = rng.sample(range(n), 2)
            if jobs[j1].q != jobs[j2].q:
                continue
            cs = rng.random() < 0.5
            t1, t2 = Theta[j2], Theta[j1]                               # j1 takes over the caregivers of j2
            if cs and len(t1) == 2:
                t1, t2 = t1[::-1], t2[::-1]                             # crosswise
            if any(c not in elig[j1] for c in t1) or any(c not in elig[j2] for c in t2):
                continue
            nPi = Pi[:]
            i1, i2 = nPi.index(j1), nPi.index(j2)
            nPi[i1], nPi[i2] = j2, j1
            nTh = Theta[:]
            nTh[j1], nTh[j2] = t1, t2
            return nPi, nTh, mu, ride
        if z < prm.sigma_SP + prm.sigma_IRS:                            # InRouteSwap
            k = rng.randrange(m)
            R = _route_of(inst, Pi, Theta, k)
            if len(R) < 2:
                continue
            ja, jb = rng.sample(R, 2)
            nPi = Pi[:]
            ia, ib = nPi.index(ja), nPi.index(jb)
            nPi[ia], nPi[ib] = jb, ja
            return nPi, Theta, mu, ride
        if z < prm.sigma_SP + prm.sigma_IRS + prm.sigma_CM and m > inst.V:   # ChangeMode (A20)
            cars = [k for k in range(m) if mu[k] == CAR]
            walks = [k for k in range(m) if mu[k] == WALK]
            if not cars or not walks:
                continue
            k1, k2 = rng.choice(cars), rng.choice(walks)
            nmu = mu[:]
            nmu[k1], nmu[k2] = WALK, CAR
            # I10: k2 now drives; riders of k1 move to k2 if same shift, otherwise walk
            same = inst.e[k1] == inst.e[k2]
            nride = [(k2 if same else -1) if d == k1 else d for d in ride]
            nride[k2] = -1
            return Pi, Theta, nmu, nride
        z0 = prm.sigma_SP + prm.sigma_IRS + prm.sigma_CM
        if z0 <= z < z0 + prm.sigma_AR:                                 # AssignRide (I10)
            w = rng.randrange(m)
            if mu[w] != WALK:
                continue
            opts = [d for d in range(m) if mu[d] == CAR and inst.e[d] == inst.e[w] and d != ride[w]
                    and ride.count(d) < prm.ride_cap]
            if ride[w] >= 0:
                opts.append(-1)                                         # walk again
            if not opts:
                continue
            nride = ride[:]
            nride[w] = rng.choice(opts)
            return Pi, Theta, mu, nride
        # MovePatient (main neighborhood)
        j = rng.randrange(n)
        i_new = rng.randrange(n)
        q = jobs[j].q
        if len(elig[j]) < q:
            continue
        th = tuple(rng.sample(elig[j], q))
        i_old = Pi.index(j)
        if i_new == i_old and set(th) == set(Theta[j]):
            continue                                                    # null move
        nPi = Pi[:]
        nPi.pop(i_old)
        nPi.insert(i_new, j)
        nTh = Theta[:]
        nTh[j] = th
        return nPi, nTh, mu, ride
    return None


# --------------------------------------------------------------- 2d SA
def simulated_annealing(inst: DayInstance, prm: SAParams, seed: int = 1,
                        init=None, t0_scale: float = 1.0) -> Result:
    """init: start solution (Pi, Theta, mu, ride) instead of a random one; t0_scale scales T0 (I13 pass 2)."""
    rng = random.Random(seed)
    if not inst.jobs:
        m = len(inst.e)
        return Result(0.0, [], [], [WALK] * m, [[] for _ in range(m)], {"cost": 0, "n_jobs": 0}, {}, [0.0] * m)
    if not inst.e:
        raise ValueError(f"day {inst.day}: jobs exist, but no caregiver is scheduled")
    T0, Tf = prm.T0 * t0_scale, prm.Tf                  # original temperatures of Ceschia et al. (A19, I7)
    I = prm.I
    levels = math.log(Tf / T0) / math.log(prm.alpha)
    Ns = I / levels

    sol = initial(inst, prm, rng) if init is None else init
    f, _ = decode(inst, *sol, prm)
    best, fbest = sol, f
    T, it = T0, 0
    while it < I:
        sampled = accepted = 0
        while sampled < Ns and accepted < prm.rho * Ns and it < I:     # Cut-off
            neu = random_move(inst, sol, prm, rng)
            sampled += 1
            it += 1
            if neu is None:
                continue
            fneu, _ = decode(inst, *neu, prm)
            delta = fneu - f
            if delta <= 0 or rng.random() < math.exp(-delta / T):      # Metropolis
                sol, f = neu, fneu
                accepted += 1
                if f < fbest - 1e-9:
                    best, fbest = sol, f
        T *= prm.alpha
        L_rest = max(1.0, math.log(Tf / T) / math.log(prm.alpha)) if T > Tf else 1.0
        Ns = (I - it) / L_rest
    return evaluate(inst, best, prm)


def evaluate(inst: DayInstance, sol, prm: SAParams) -> Result:
    """Full decode of a solution (Pi, Theta, mu, ride) into a Result."""
    cost, det = decode(inst, *sol, prm, full=True)
    return Result(cost, sol[0], sol[1], sol[2], det["routes"], det["kpi"], det["tard"], det["OT"], sol[3])
