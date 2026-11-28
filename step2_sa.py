"""Schritt 2: Taegliche Tourenplanung mit Multi-Neighborhood SA nach Ceschia et al. (2024).

Loesung = (Pi, Theta, mu):
  Pi    Liste der Job-Indizes 0..n-1 (globale Reihenfolge)
  Theta Liste, Theta[j] = (c1,) oder (c1, c2), Eintraege sind Kraft-Indizes 0..m-1
  mu    Liste, mu[k] = 0 (car) oder 1 (walk)
Kraefte werden innerhalb eines Tages lokal 0..m-1 durchnummeriert, nurse_ids bildet
auf die globale Nummer aus Schritt 1 ab.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

from config import SAParams
from step0_data import Job, mean_nn_travel

CAR, WALK = 0, 1


@dataclass
class DayInstance:
    day: int
    jobs: list[Job]
    nurse_ids: list[int]        # globale Kraft-Nr. je lokalem Index
    e: list[int]
    l: list[int]
    tau: tuple                  # (tau_car, tau_walk) als verschachtelte Listen (schneller als numpy-Indexing)
    V: int
    elig: list[list[int]] = field(default_factory=list)
    critical: list[bool] = field(default_factory=list)
    tau_bar: float = 0.0

    @classmethod
    def build(cls, day, jobs, nurse_ids, e, l, tau_car, tau_walk, V):
        inst = cls(day, jobs, nurse_ids, e, l, (tau_car.tolist(), tau_walk.tolist()), V)
        m = len(nurse_ids)
        for j in jobs:
            # A15: k zulaessig fuer j, wenn e_k <= b_j und a_j + p_j <= l_k
            el = [k for k in range(m) if e[k] <= j.b and j.a + j.p <= l[k]]
            crit = len(el) < j.q
            if crit:                                     # INITIAL Zeile 3: Signal fuer Schritt 3
                el = list(range(m))
            inst.elig.append(el)
            inst.critical.append(crit)
        share = min(1.0, V / m) if m else 0.0
        inst.tau_bar = mean_nn_travel([j.loc for j in jobs], tau_car, tau_walk, share)
        return inst


@dataclass
class Result:
    cost: float
    Pi: list
    Theta: list
    mu: list
    routes: dict          # lokale Kraft -> [(job_idx, start)]
    kpi: dict
    tard: dict            # (job_idx, k) -> Verspaetung
    OT: list


# ----------------------------------------------------------------- 2a DECODE
def decode(inst: DayInstance, Pi, Theta, mu, prm: SAParams, full: bool = False):
    """Scheduling-Prozedur (FUNKTION DECODE). full=True liefert zusaetzlich Routen und KPIs."""
    jobs, tau = inst.jobs, inst.tau
    m = len(inst.e)
    time = list(inst.e)
    pos = [0] * m
    TT = [0] * m
    tmat = [tau[mu[k]] for k in range(m)]
    sum_t = 0.0
    max_t = 0.0
    routes = [[] for _ in range(m)] if full else None
    tard = {} if full else None
    wait = [0.0] * m if full else None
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
                s1 = s2 - jb.dmax                       # c1 wartet
            pairs = ((c1, s1, d1, arr1), (c2, s2, d2, arr2))
        else:
            pairs = ((c1, s1, d1, arr1),)
        for c, s, dd, arr in pairs:
            TT[c] += dd
            td = s - jb.b
            if td > 0:
                sum_t += td
                if td > max_t:
                    max_t = td
            time[c] = s + jb.p
            pos[c] = loc
            if full:
                routes[c].append((j, s))
                tard[(j, c)] = max(0.0, td)
                wait[c] += s - arr
    OT = [0.0] * m
    ret = [0.0] * m
    for k in range(m):                                   # Rueckfahrt zum Depot
        if pos[k] == 0 and time[k] == inst.e[k]:
            ret[k] = inst.e[k]                           # leere Route
            continue
        back = tmat[k][pos[k]][0]
        TT[k] += back
        ret[k] = time[k] + back
        OT[k] = max(0.0, ret[k] - inst.l[k])
    cost = prm.w1 * sum(TT) + prm.w2 * sum_t + prm.w3 * max_t + prm.w4 * sum(OT)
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
        "OT_per_nurse": {inst.nurse_ids[k]: OT[k] for k in range(m)},
        "wait_total": sum(wait),
        "util_per_nurse": {inst.nurse_ids[k]: (service[k] + TT[k]) / shift_len[k] for k in range(m)},
        "car_nurses": [inst.nurse_ids[k] for k in range(m) if mu[k] == CAR],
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
    return Pi, Theta, mu


# ------------------------------------------------------------ 2c RANDOM_MOVE
def _route_of(inst, Pi, Theta, k):
    return [j for j in Pi if k in Theta[j]]


def random_move(inst: DayInstance, sol, prm: SAParams, rng: random.Random, max_tries: int = 20):
    """Liefert eine Nachbarloesung (neue Listen) und den Namen der Nachbarschaft."""
    Pi, Theta, mu = sol
    n, m = len(Pi), len(mu)
    jobs, elig = inst.jobs, inst.elig
    for _ in range(max_tries):
        z = rng.random()
        if z < prm.sigma_SP:                                            # SwapPatients
            j1, j2 = rng.sample(range(n), 2)
            if jobs[j1].q != jobs[j2].q:
                continue
            cs = rng.random() < 0.5
            t1, t2 = Theta[j2], Theta[j1]                               # j1 uebernimmt Kraefte von j2
            if cs and len(t1) == 2:
                t1, t2 = t1[::-1], t2[::-1]                             # ueber Kreuz
            if any(c not in elig[j1] for c in t1) or any(c not in elig[j2] for c in t2):
                continue
            nPi = Pi[:]
            i1, i2 = nPi.index(j1), nPi.index(j2)
            nPi[i1], nPi[i2] = j2, j1
            nTh = Theta[:]
            nTh[j1], nTh[j2] = t1, t2
            return (nPi, nTh, mu), "SP"
        if z < prm.sigma_SP + prm.sigma_IRS:                            # InRouteSwap
            k = rng.randrange(m)
            R = _route_of(inst, Pi, Theta, k)
            if len(R) < 2:
                continue
            ja, jb = rng.sample(R, 2)
            nPi = Pi[:]
            ia, ib = nPi.index(ja), nPi.index(jb)
            nPi[ia], nPi[ib] = jb, ja
            return (nPi, Theta, mu), "IRS"
        if z < prm.sigma_SP + prm.sigma_IRS + prm.sigma_CM and m > inst.V:   # ChangeMode (A20)
            cars = [k for k in range(m) if mu[k] == CAR]
            walks = [k for k in range(m) if mu[k] == WALK]
            if not cars or not walks:
                continue
            k1, k2 = rng.choice(cars), rng.choice(walks)
            nmu = mu[:]
            nmu[k1], nmu[k2] = WALK, CAR
            return (Pi, Theta, nmu), "CM"
        # MovePatient (Hauptnachbarschaft)
        j = rng.randrange(n)
        i_new = rng.randrange(n)
        q = jobs[j].q
        if len(elig[j]) < q:
            continue
        th = tuple(rng.sample(elig[j], q))
        i_old = Pi.index(j)
        if i_new == i_old and set(th) == set(Theta[j]):
            continue                                                    # Nullzug
        nPi = Pi[:]
        nPi.pop(i_old)
        nPi.insert(i_new, j)
        nTh = Theta[:]
        nTh[j] = th
        return (nPi, nTh, mu), "MP"
    return None, None


# --------------------------------------------------------------- 2d SA
def simulated_annealing(inst: DayInstance, prm: SAParams, seed: int = 1, verbose: bool = False) -> Result:
    rng = random.Random(seed)
    if not inst.jobs:
        return Result(0.0, [], [], [WALK] * len(inst.e), {}, {"cost": 0, "n_jobs": 0}, {}, [0.0] * len(inst.e))
    if not inst.e:
        raise ValueError(f"Tag {inst.day}: Jobs vorhanden, aber keine Kraft eingeteilt")
    phi = inst.tau_bar / prm.ref_travel if inst.tau_bar > 0 else 1.0     # A19
    T0, Tf = phi * prm.T0, phi * prm.Tf
    I = prm.I
    levels = math.log(Tf / T0) / math.log(prm.alpha)
    Ns = I / levels

    sol = initial(inst, prm, rng)
    f, _ = decode(inst, *sol, prm)
    best, fbest = sol, f
    T, it = T0, 0
    stats = {"MP": [0, 0], "SP": [0, 0], "IRS": [0, 0], "CM": [0, 0]}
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
    cost, det = decode(inst, *best, prm, full=True)
    det["kpi"]["moves"] = stats
    return Result(cost, best[0], best[1], best[2], det["routes"], det["kpi"], det["tard"], det["OT"])
