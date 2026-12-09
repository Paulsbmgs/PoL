"""Writes a fixed number of random disruptions to events_june.csv (input of main_june.py).

Usage (in the folder "PoL Code Test", after main.py has written the weekly plan to ./results/):
    python generate_events_june.py

The number of events per type and the seed are set below. Only valid events are drawn: absences of
caregivers who work on that weekday, cancellations and appointments of visits that exist on that weekday,
changes of condition of patients who need only one caregiver. events_june.csv is overwritten.
"""
from __future__ import annotations

import os
import random

import pandas as pd

from config import DAYS, SHIFTS
from config_june import JuneParams
from main import HERE
from main_june import COLUMNS, month_dates, write_events

N_ABSENCE = 3        # caregiver cannot work
N_APPOINTMENT = 4    # patient has a medical appointment (time between 09:00 and 17:00)
N_CANCEL = 4         # patient cancels all visits of a day
N_CONDITION = 1      # patient needs two caregivers from then on
N_BREAKDOWN = 1      # one vehicle in the garage
SEED = 1


def main():
    rng = random.Random(SEED)
    dates = month_dates(JuneParams())
    shifts = pd.read_csv(os.path.join(HERE, "results", "shift_plan.csv"), index_col=0)
    jobs = pd.read_csv(os.path.join(HERE, "results", "jobs.csv"))
    rows = []

    for _ in range(N_ABSENCE):
        day = rng.choice(dates)
        on_duty = [k + 1 for k in range(len(shifts)) if shifts.iat[k, day.weekday()] in SHIFTS]
        rows.append([day, "absence", rng.choice(on_duty), ""])

    for _ in range(N_APPOINTMENT):
        day = rng.choice(dates)
        t = rng.randrange(9 * 60, 17 * 60 + 1, 15)
        rows.append([day, "appointment", rng.choice(sorted(set(jobs["patient"]))), f"{t // 60:02d}:{t % 60:02d}"])

    for _ in range(N_CANCEL):
        day = rng.choice(dates)
        j = jobs[jobs["weekday"] == DAYS[day.weekday()]].sample(1, random_state=rng.randrange(10**9)).iloc[0]
        rows.append([day, "cancel", j["patient"], ""])

    singles = sorted(set(jobs["patient"]) - set(jobs.loc[jobs["q"] == 2, "patient"]))
    for p in rng.sample(singles, N_CONDITION):
        rows.append([rng.choice(dates), "condition", p, ""])

    for _ in range(N_BREAKDOWN):
        rows.append([rng.choice(dates), "breakdown", "", ""])

    ev = pd.DataFrame(rows, columns=COLUMNS)
    ev = ev.sort_values("date", kind="stable").astype(str)
    path = os.path.join(HERE, "events_june.csv")
    write_events(ev, path)
    print(f"{len(ev)} events written to {path}")


if __name__ == "__main__":
    main()
