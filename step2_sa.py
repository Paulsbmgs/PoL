"""Step 2: daily route planning with multi-neighborhood SA following Ceschia et al. (2024).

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
from step0_data import Job, mean_nn_travel, mean_pair_travel

CAR, WALK = 0, 1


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
    tau_bar: float = 0.0        # mean travel time to the 3 nearest neighbors (KPI, as in step 0)
    tau_avg: float = 0.0        # mean travel time over all pairs, used to scale the temperature (A19)
    drive: list = field(default_factory=list)   # pure driving time without parking (I10)
    pref: list = field(default_factory=list)    # I13: per job the local caregivers of the patient's core team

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
        share = min(1.0, V / m) if m else 0.0
        locs = [j.loc for j in jobs]
        inst.tau_bar = mean_nn_travel(locs, tau_car, tau_walk, share)
        inst.tau_avg = mean_pair_travel(locs, tau_car, tau_walk, share)
        return inst

    def set_pools(self, pools: dict):
        """I13: pools = {patient: set of global caregiver ids}; empty dict disables the penalty."""
        loc = {g: k for k, g in enumerate(self.nurse_ids)}
        self.pref = [frozenset(loc[g] for g in pools.get(j.patient, ()) if g in loc) for j in self.jobs] \
            if pools else []


@dataclass
class Result:
    cost: float
    Pi: list
    Theta: list
    mu: list
    routes: dict          # local caregiver -> [(job_idx, start)]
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
            s2 = s1 + jb.dmin
            if arr2 > s2:
                s2 = arr2
            if s2 > s1 + jb.dmax:
                s1 = s2 - jb.dmax                       # c1 waits
            pairs = ((c1, s1, d1, arr1), (c2, s2, d2, arr2))
        else:
            pairs = ((c1, s1, d1, arr1),)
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
            + prm.w_walk * walk_ex + prm.w_wait * wait_sum + prm.w_cont * foreign)
    if not full:
        return cost, None
    service = [sum(jobs[j].p for j, _ in routes[k]) for k in range(m)]
    shift_len = [inst.l[k] - inst.e[k] for k in range(m)]
    kpi = {
        "cost": cost,
        "travel_total": sum(TT),
        "travel_per_nurse": {inst.nurse_ids[k]: TT[k] for k in range(m)},
        "tard_sum": sum_t,
        "tard_max": max_t,
        "OT_total": sum(OT),
        "walk_excess": walk_ex,
        "OT_per_nurse": {inst.nurse_ids[k]: OT[k] for k in range(m)},
        "wait_total": wait_sum,
        "wait_per_nurse": {inst.nurse_ids[k]: wait[k] for k in range(m)},
        "foreign_visits": foreign if pref else None,
        "caregiver_visits": sum(jb.q for jb in jobs),
        "util_per_nurse": {inst.nurse_ids[k]: (service[k] + TT[k]) / shift_len[k] for k in range(m)},
        "car_nurses": [inst.nurse_ids[k] for k in range(m) if mu[k] == CAR],
        "ride_with": {inst.nurse_ids[r]: inst.nurse_ids[d] for d, rs in groups.items() for r in rs},
        "n_jobs": len(jobs),
        "n_nurses": m,
        "n_critical": sum(inst.critical),
        "return": {inst.nurse_ids[k]: ret[k] for k in range(m)},
    }
    return cost, {"routes": routes, "tard": tard, "OT": OT, "kpi": kpi, "TT": TT}


# ---------------------------------------------------------------- 2b INITIAL
def initial(inst: DayInstance, prm: SAParams, rng: random.Random):
    n, m = len(inst.jobs), len(inst.e)
    Pi = list(range(n))
    if prm.initial_sorted:
        Pi.sort(key=lambda j: inst.jobs[j].a)
    else:
        rng.shuffle(Pi)
    Theta = [tuple(rng.sample(inst.elig[j], inst.jobs[j].q)) for j in range(n)]
    cars = set(rng.sample(range(m), min(inst.V, m)))
    mu = [CAR if k in cars else WALK for k in range(m)]
    return Pi, Theta, mu, [-1] * m                       # no car sharing at the start


# ------------------------------------------------------------ 2c RANDOM_MOVE
def _route_of(inst, Pi, Theta, k):
    return [j for j in Pi if k in Theta[j]]


def random_move(inst: DayInstance, sol, prm: SAParams, rng: random.Random, max_tries: int = 20):
    """Returns a neighboring solution (new lists) and the name of the neighborhood."""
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
            return (nPi, nTh, mu, ride), "SP"
        if z < prm.sigma_SP + prm.sigma_IRS:                            # InRouteSwap
            k = rng.randrange(m)
            R = _route_of(inst, Pi, Theta, k)
            if len(R) < 2:
                continue
            ja, jb = rng.sample(R, 2)
            nPi = Pi[:]
            ia, ib = nPi.index(ja), nPi.index(jb)
            nPi[ia], nPi[ib] = jb, ja
            return (nPi, Theta, mu, ride), "IRS"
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
            return (Pi, Theta, nmu, nride), "CM"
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
            return (Pi, Theta, mu, nride), "AR"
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
        return (nPi, nTh, mu, ride), "MP"
    return None, None


# --------------------------------------------------------------- 2d SA
def simulated_annealing(inst: DayInstance, prm: SAParams, seed: int = 1, verbose: bool = False,
                        init=None, t0_scale: float = 1.0) -> Result:
    """init: start solution (Pi, Theta, mu, ride) instead of a random one; t0_scale scales T0 (I13 pass 2)."""
    rng = random.Random(seed)
    if not inst.jobs:
        return Result(0.0, [], [], [WALK] * len(inst.e), {}, {"cost": 0, "n_jobs": 0}, {}, [0.0] * len(inst.e))
    if not inst.e:
        raise ValueError(f"day {inst.day}: jobs exist, but no caregiver is scheduled")
    # A19: rescale T0, Tf like Ceschia et al. (Sec. 6.2): ratio of the mean pairwise travel time to that of
    # the Kummer training instances (ref_travel ~ 18 min); tau_bar (nearest neighbors) would underestimate it
    phi = inst.tau_avg / prm.ref_travel if inst.tau_avg > 0 else 1.0
    phi *= prm.w1 / prm.ref_w1          # costs scale with w1, so T must scale too (I9)
    T0, Tf = max(phi * prm.T0 * t0_scale, phi * prm.Tf * 1.01), phi * prm.Tf
    I = prm.I
    levels = math.log(Tf / T0) / math.log(prm.alpha)
    Ns = I / levels

    sol = initial(inst, prm, rng) if init is None else init
    f, _ = decode(inst, *sol, prm)
    best, fbest = sol, f
    T, it = T0, 0
    stats = {"MP": [0, 0], "SP": [0, 0], "IRS": [0, 0], "CM": [0, 0], "AR": [0, 0]}
    while it < I:
        sampled = accepted = 0
        while sampled < Ns and accepted < prm.rho * Ns and it < I:     # Cut-off
            neu, kind = random_move(inst, sol, prm, rng)
            sampled += 1
            it += 1
            if neu is None:
                continue
            fneu, _ = decode(inst, *neu, prm)
            delta = fneu - f
            stats[kind][0] += 1
            if delta <= 0 or rng.random() < math.exp(-delta / T):      # Metropolis
                sol, f = neu, fneu
                accepted += 1
                stats[kind][1] += 1
                if f < fbest - 1e-9:
                    best, fbest = sol, f
        T *= prm.alpha
        L_rest = max(1.0, math.log(Tf / T) / math.log(prm.alpha)) if T > Tf else 1.0
        Ns = (I - it) / L_rest
        if verbose and it % 50_000 < sampled:
            print(f"  it={it:>8} T={T:7.3f} f={f:9.2f} best={fbest:9.2f}")
    res = evaluate(inst, best, prm)
    res.kpi["moves"] = stats
    return res


def evaluate(inst: DayInstance, sol, prm: SAParams) -> Result:
    """Full decode of a solution (Pi, Theta, mu, ride) into a Result."""
    cost, det = decode(inst, *sol, prm, full=True)
    return Result(cost, sol[0], sol[1], sol[2], det["routes"], det["kpi"], det["tard"], det["OT"], sol[3])
