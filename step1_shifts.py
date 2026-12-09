"""Step 1: deterministic shift planning model (ALGORITHM 1), PuLP with Gurobi."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pulp

from config import N_SLOTS, SHIFTS, SLOT_LEN, ShiftParams


@dataclass
class ShiftPlan:
    x: dict                    # x[k,d,s] in {0,1}
    K: dict[int, list[int]]    # K_d
    e: dict[int, dict[int, int]]   # e[d][k]
    l: dict[int, dict[int, int]]   # l[d][k]
    shift_of: dict[int, dict[int, str]]  # shift_of[d][k] = "M" | "A"
    u: np.ndarray              # understaffing 7 x 24
    U: float
    status: str
    solver: str = ""


def coverage() -> dict[tuple[str, int], int]:
    """cov[s,t] = 1 if shift s fully covers slot t."""
    return {(s, t): int(e <= t * SLOT_LEN and (t + 1) * SLOT_LEN <= l)
            for s, (e, l) in SHIFTS.items() for t in range(N_SLOTS)}


def _solver(msg, time_limit):
    """Gurobi via gurobipy (pip install gurobipy). Without a license, the restricted pip license applies
    (max. 2000 variables and constraints); the model has 476 variables and about 270 constraints."""
    g = pulp.GUROBI(msg=msg, timeLimit=time_limit)
    if not g.available():
        raise RuntimeError("Gurobi not available: pip install gurobipy")
    return g


def _build(r, prm: ShiftParams):
    K, D, S, T = range(prm.n_nurses), range(7), list(SHIFTS), range(N_SLOTS)
    cov = coverage()
    m = pulp.LpProblem("ShiftPlanning", pulp.LpMinimize)
    x = {k: {d: {s: pulp.LpVariable(f"x_{k}_{d}_{s}", cat="Binary") for s in S} for d in D} for k in K}
    u = {d: {t: pulp.LpVariable(f"u_{d}_{t}", lowBound=0) for t in T} for d in D}
    o = {d: {t: pulp.LpVariable(f"o_{d}_{t}", lowBound=0) for t in T} for d in D}
    m += pulp.lpSum(prm.c_u * u[d][t] + prm.c_o * o[d][t] for d in D for t in T)        # (Z1)
    for k in K:
        for d in D:
            m += pulp.lpSum(x[k][d][s] for s in S) <= 1, f"N1_{k}_{d}"
    for d in D:
        for t in T:
            m += (pulp.lpSum(cov[s, t] * x[k][d][s] for k in K for s in S)
                  + u[d][t] - o[d][t] == int(r[d, t])), f"N2_{d}_{t}"
    for k in K:
        tot = pulp.lpSum(x[k][d][s] for d in D for s in S)
        m += tot >= prm.n_min, f"N3min_{k}"
        m += tot <= prm.n_max, f"N3max_{k}"
        if prm.weekend_max is not None:
            m += pulp.lpSum(x[k][d][s] for d in (5, 6) for s in S) <= prm.weekend_max, f"N4_{k}"
    return m, x, u


def solve_shifts(r: np.ndarray, prm: ShiftParams, msg: bool = False) -> ShiftPlan:
    m, x, u = _build(r, prm)
    solver = _solver(msg, prm.time_limit)
    m.solve(solver)
    status = pulp.LpStatus[m.status]
    if not (status in ("Optimal", "Not Solved") and m.sol_status in (1, 2)):
        raise RuntimeError(f"shift model: {status}")

    K, S = range(prm.n_nurses), list(SHIFTS)
    xv = {(k, d, s): int(round(x[k][d][s].value() or 0)) for k in K for d in range(7) for s in S}
    Kd, e, l, sh = {}, {}, {}, {}
    for d in range(7):                                                               # lines 6 to 9
        Kd[d], e[d], l[d], sh[d] = [], {}, {}, {}
        for k in K:
            for s in S:
                if xv[k, d, s]:
                    Kd[d].append(k); e[d][k], l[d][k] = SHIFTS[s]; sh[d][k] = s
    uv = np.array([[u[d][t].value() or 0 for t in range(N_SLOTS)] for d in range(7)])
    return ShiftPlan(xv, Kd, e, l, sh, uv, float(uv.sum()), status, type(solver).__name__)
