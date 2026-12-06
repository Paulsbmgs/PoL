"""Central parameters for all steps.

Every number that comes from an assumption is marked with its number from the document
"POL Loesungsansatz Schichtplanung und Tourenplanung (Pseudocode)" (A1 to A20).
Assumptions that were only added during implementation are called I1, I2, ...
and are collected in README.md.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


# ---------------------------------------------------------------- Time (A1, A3)
HORIZON = 720                 # minutes from 08:00 (t = 0) to 20:00 (t = 720)       // A1
SLOT_LEN = 30                 # 30-min slots
N_SLOTS = HORIZON // SLOT_LEN # 24 slots
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SHIFTS = {"M": (0, 480), "A": (240, 720)}  # M (morning) 08:00 to 16:00, A (afternoon) 12:00 to 20:00  // A3


@dataclass
class DataParams:
    """Step 0."""
    min_dur: int = 3               # duration outside [3, 120] is treated as an error // A9
    max_dur: int = 120
    fallback_dur: int = 28         # global median                                   // A9
    visit_gap: int = 5             # rows with same (patient, date) within 10 min = one visit
    regular_freq: float = 0.5      # slot counts as regular from 50 % of the weekdays // A7
    tw_low: float = 0.1            # time window: from the 10th percentile of arrivals // A8, I8
    tw_high: float = 0.9           #   to the 90th percentile of visit ends (whole visit inside)
    tw_round: int = 15             # start rounded down, end rounded up to quarter hours // I8
    double_share: float = 0.5      # q = 2 from 50 % double visits                   // A10
    # time-of-day slots in minutes from 08:00: morning < 11:00, midday < 14:30, afternoon < 17:00, otherwise evening
    slot_bounds: tuple = (180, 390, 540)
    beta: float = 1.2              # buffer for staffing demand                      // A18
    park_time: int = 4             # parking time per car trip                       // A12
    # ---- I1: synthetic travel times instead of OSRM/Google Maps (see README)
    car_speed_kmh: float = 25.0    # average urban speed by car                      // I1
    walk_speed_kmh: float = 4.8    # walking speed                                   // I1
    detour: float = 1.3            # detour factor straight line -> road             // I1
    addr_radius_km: float = 0.6    # spread of random addresses around the area center // A11, I2
    seed: int = 42                 # makes the random addresses reproducible


@dataclass
class ShiftParams:
    """Step 1."""
    n_nurses: int = 10                                     # A2
    n_min: int = 5                                         # A4
    n_max: int = 5                                         # A4
    c_u: float = 100.0                                     # cost of understaffing per slot
    c_o: float = 1.0                                       # cost of overstaffing per slot
    weekend_max: int | None = 1                            # (N4), None disables it
    time_limit: int = 60                                   # seconds
    solver: str = "auto"                                   # "gurobi" | "cbc" | "highs" | "auto" (Gurobi, otherwise CBC)
    # avail[k][d] = 0 for vacation or requested day off; None = all available
    avail: list | None = None


@dataclass
class SAParams:
    """Step 2, Ceschia et al. (2024) Table 3 plus adjustments."""
    V: int = 4                     # vehicles                                        // A13
    w1: float = 1 / 4              # travel time                                     // A16
    w2: float = 1 / 4              # total tardiness
    w3: float = 1 / 4              # max. tardiness
    w4: float = 1 / 4              # overtime (to be calibrated)
    T0: float = 6.11
    Tf: float = 0.13
    alpha: float = 0.9863
    rho: float = 0.063
    sigma_SP: float = 0.04
    sigma_IRS: float = 0.04
    sigma_CM: float = 0.04         # new neighborhood ChangeMode                     // A20
    # ---- car sharing (I10): a driver drops walkers of the same shift at their first patient
    #      at the start of the shift and picks them up after their last patient
    sigma_AR: float = 0.04         # new neighborhood AssignRide; 0 disables car sharing // I10
    ride_cap: int = 3              # passengers per car (4 seats)                     // I10
    drop_time: int = 1             # minutes per stop to drop off / pick up (no parking) // I10
    # ---- maximum walking time per leg (I11): every minute above max_walk costs w_walk
    max_walk: int = 20             # max. walking time per leg in minutes            // I11
    w_walk: float = 10.0           # penalty per minute above max_walk (= 40 travel minutes at w1 = 1/4) // I11
    # ---- waiting time (I12): idle minutes within a route (early arrival, waiting for the partner
    #      of a double visit or for the car-sharing pick-up); idle time after the last visit is free
    w_wait: float = 1 / 8          # weight per waiting minute (half of w1); 0 disables     // I12
    # ---- continuity of care (I13): pass 1 solves the week as usual, its cont_pool caregivers with the
    #      most visits per patient form the patient's core team; pass 2 penalizes visits by anyone else
    w_cont: float = 2.0            # penalty per visit by a non-core caregiver (= 8 travel min); 0 disables // I13
    cont_pool: int = 3             # core team size per patient                       // I13
    cont_t0: float = 0.3           # pass 2 starts from the pass-1 solution at cont_t0 * T0 // I13
    I: int = 100_000               # A19 states 10^6; default is smaller here for quick test runs (I3)
    ref_travel: float = 18.0       # mean pairwise travel time of the Kummer instances, for scaling T // A19
    ref_w1: float = 1 / 3          # travel weight T0/Tf were tuned for (Ceschia); T is scaled by w1/ref_w1 // I9
    initial_sorted: bool = False   # initial permutation random (Ceschia) or sorted by a[j]


@dataclass
class MainParams:
    """Step 3."""
    theta_tard: float = 15.0       # max. tardiness per job in min
    theta_OT: float = 30.0         # overtime per caregiver in min
    max_iter: int = 5              # 1 = purely sequential procedure
    runs: int = 3                  # SA runs per day (Ceschia: 10)
    workers: int = os.cpu_count() or 1   # processes for parallel days (logical CPUs); 1 = sequential


@dataclass
class Params:
    data: DataParams = field(default_factory=DataParams)
    shift: ShiftParams = field(default_factory=ShiftParams)
    sa: SAParams = field(default_factory=SAParams)
    main: MainParams = field(default_factory=MainParams)
