"""Step 1: deterministic shift planning model (ALGORITHM 1), PuLP + CBC."""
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
    shift_of: dict[int, dict[int, str]]  # shift_of[d][k] = "F" | "S"
    u: np.ndarray              # understaffing 7 x 24
    o: np.ndarray              # overstaffing 7 x 24
    U: float
    status: str
    log: list[str]
    solver: str = ""


def coverage() -> dict[tuple[str, int], int]:
    """cov[s,t] = 1 if shift s fully covers slot t."""
    return {(s, t): int(e <= t * SLOT_LEN and (t + 1) * SLOT_LEN <= l)
            for s, (e, l) in SHIFTS.items() for t in range(N_SLOTS)}


def _var(model, name, lowBound=None, cat="Continuous"):
    """Create a variable, compatible with PuLP 2.x (LpVariable) and 4.x (model.add_variable)."""
    if hasattr(model, "add_variable"):
        return model.add_variable(name, lowBound=lowBound, cat=cat)
    return pulp.LpVariable(name, lowBound=lowBound, cat=cat)


def _solver(name, msg, time_limit):
    """Choose the solver: "gurobi", "cbc", "highs" or "auto" (Gurobi if available, otherwise CBC, otherwise HiGHS).

    Gurobi runs via gurobipy (pip install gurobipy). Without a license, the restricted
    pip license applies (max. 2000 variables and constraints); the model here has
    476 variables and about 270 constraints and therefore fits.
    """
    name = name.lower()
    if name in ("gurobi", "auto"):
        g = pulp.GUROBI(msg=msg, timeLimit=time_limit)
        if g.available():
            return g
        if name == "gurobi":
            raise RuntimeError("Gurobi nicht verfuegbar: pip install gurobipy (und ggf. Lizenz einrichten)")
    if name in ("cbc", "auto") and hasattr(pulp, "PULP_CBC_CMD"):
        return pulp.PULP_CBC_CMD(msg=msg, timeLimit=time_limit)
    return pulp.HiGHS(msg=msg, timeLimit=time_limit)


def _build(r, prm: ShiftParams, n_min, weekend_max):
    K, D, S, T = range(prm.n_nurses), range(7), list(SHIFTS), range(N_SLOTS)
    avail = prm.avail or [[1] * 7 for _ in K]
    cov = coverage()
    m = pulp.LpProblem("Schichtplanung", pulp.LpMinimize)
    x = {k: {d: {s: _var(m, f"x_{k}_{d}_{s}", cat="Binary") for s in S} for d in D} for k in K}
    u = {d: {t: _var(m, f"u_{d}_{t}", lowBound=0) for t in T} for d in D}
    o = {d: {t: _var(m, f"o_{d}_{t}", lowBound=0) for t in T} for d in D}
    m += pulp.lpSum(prm.c_u * u[d][t] + prm.c_o * o[d][t] for d in D for t in T)        # (Z1)
    for k in K:
        for d in D:
            m += pulp.lpSum(x[k][d][s] for s in S) <= avail[k][d], f"N1_{k}_{d}"
    for d in D:
        for t in T:
            m += (pulp.lpSum(cov[s, t] * x[k][d][s] for k in K for s in S)
                  + u[d][t] - o[d][t] == int(r[d, t])), f"N2_{d}_{t}"
    for k in K:
        tot = pulp.lpSum(x[k][d][s] for d in D for s in S)
        m += tot >= n_min, f"N3min_{k}"
        m += tot <= prm.n_max, f"N3max_{k}"
        if weekend_max is not None:
            m += pulp.lpSum(x[k][d][s] for d in (5, 6) for s in S) <= weekend_max, f"N4_{k}"
    return m, x, u, o


def solve_shifts(r: np.ndarray, prm: ShiftParams, msg: bool = False) -> ShiftPlan:
    log = []
    n_min, wmax = prm.n_min, prm.weekend_max
    while True:
        m, x, u, o = _build(r, prm, n_min, wmax)
        solver = _solver(prm.solver, msg, prm.time_limit)
        m.solve(solver)
        status = pulp.LpStatus[m.status]
        if status in ("Optimal", "Not Solved") and m.sol_status in (1, 2):
            break
        # line 5: infeasible -> first remove (N4), then lower n_min
        if wmax is not None:
            log.append("unzulaessig: (N4) entfernt"); wmax = None
        elif n_min > 0:
            n_min -= 1; log.append(f"unzulaessig: n_min auf {n_min} gesenkt")
        else:
            raise RuntimeError("Schichtmodell unzulaessig, avail pruefen")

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
    ov = np.array([[o[d][t].value() or 0 for t in range(N_SLOTS)] for d in range(7)])
    return ShiftPlan(xv, Kd, e, l, sh, uv, ov, float(uv.sum()), status, log, type(solver).__name__)
