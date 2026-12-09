"""Parameters for challenge 2 (monthly plan for June 2026), on top of config.py.

config.py stays unchanged; everything June-specific is added here. Assumptions added for
challenge 2 are called J1, J2, ... (see the module docstring of main_june.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from config import Params, SAParams


@dataclass
class SAParamsJune(SAParams):
    """SA parameters plus the stability penalty (J1) used by step2_sa_june.py."""
    w_chg: float = 2.0             # per visit made by another caregiver than in the weekly plan  // J1
    w_dev: float = 0.25            # per minute a visit starts more than dev_tol off the weekly plan // J1
    dev_tol: int = 15              # start shifts up to 15 min do not count as a change           // J1
    w_appt: float = 100.0          # per medical appointment without a car and per minute late   // J7


@dataclass
class JuneParams:
    """Month loop (main_june.py)."""
    year: int = 2026
    month: int = 6                 # June; any other month only needs these two numbers        // J2
    t0_scale: float = 0.3          # repair starts from the weekly plan at t0_scale * T0 (as in I13)
    runs: int = 3                  # SA runs per repaired day, the best one is kept


@dataclass
class ParamsJune(Params):
    sa: SAParamsJune = field(default_factory=SAParamsJune)
    june: JuneParams = field(default_factory=JuneParams)
