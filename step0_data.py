"""Step 0: data preparation (ALGORITHM 0).

Provides jobs per weekday, travel time matrices tau_car / tau_walk and the
staffing demand r[d,t] for step 1.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from config import DAYS, HORIZON, N_SLOTS, SLOT_LEN, DataParams

# I2: area centers (lat, lon) in Oeiras = place locations from OpenStreetMap (Nominatim, place=town/neighbourhood),
# rounded to 4 decimals (approx. 10 m). Only used for synthetic addresses; real ones are not available for data protection reasons (A11).
AREA_CENTERS = {
    "Algés": (38.7028, -9.2288),
        # 38.7027915, -9.2287735
    "Linda-a-Velha": (38.7145, -9.2457),
        # 38.7144913, -9.2457005
    "Carnaxide": (38.7255, -9.2463),
        # 38.7255312, -9.2463156
    "Outurela": (38.7235, -9.2287),
        # 38.7235465, -9.2286819
    "Barronhos": (38.7189, -9.2312),
        # 38.7188560, -9.2312003
}
# A11: APOIO headquarters, coordinates taken from Google Maps (rounded to 4 decimals, approx. 10 m)
DEPOT = (38.7241, -9.2237)
DEPOT_AREA = "Depot"  # separate area, so that the "same area" rule (A12) does not apply to the depot


@dataclass
class Job:
    jid: int          # globally unique
    patient: int
    day: int          # 0 = Mon ... 6 = Sun
    slot: str         # morning | midday | afternoon | evening
    loc: int          # node index, depot = 0
    a: int            # earliest service start (min from 08:00)
    b: int            # latest service end (whole visit inside [a, b], I8)
    p: int            # service duration
    q: int            # 1 or 2 caregivers (2 = both start together)


@dataclass
class Prepared:
    jobs: dict[int, list[Job]]   # J[d]
    tau_car: np.ndarray          # (n+1) x (n+1), index 0 = depot
    tau_walk: np.ndarray
    r: np.ndarray                # 7 x 24
    tau_bar: float
    nodes: pd.DataFrame          # nodes with patient, area, lat, lon
    tau_drive: np.ndarray | None = None  # pure driving time without parking (car sharing, I10)


# ------------------------------------------------------------------ Reading
def _to_minutes(v) -> float:
    """Clock time (time, str 'HH:MM[:SS]', Timestamp) -> minutes from 08:00."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return np.nan
    if isinstance(v, (dt.time, dt.datetime, pd.Timestamp)):
        return v.hour * 60 + v.minute + v.second / 60 - 480
    s = str(v).strip()
    if not s or s.lower() == "nan":
        return np.nan
    parts = s.split(":")
    try:
        h, m = int(parts[0]), int(parts[1])
        sec = int(parts[2]) if len(parts) > 2 else 0
    except (ValueError, IndexError):
        return np.nan
    return h * 60 + m + sec / 60 - 480


def _to_date(v):
    if isinstance(v, (dt.datetime, pd.Timestamp)):
        return pd.Timestamp(v).normalize()
    if isinstance(v, dt.date):
        return pd.Timestamp(v)
    try:
        return pd.to_datetime(str(v).strip(), dayfirst=True).normalize()  # sheets Apr/May: dd/mm/yyyy
    except (ValueError, TypeError):
        return pd.NaT


def load_rows(xlsx_path: str, prm: DataParams) -> pd.DataFrame:
    """Lines 1 to 4 of ALGORITHM 0."""
    sheets = pd.read_excel(xlsx_path, sheet_name=None, dtype=object)
    df = pd.concat(sheets.values(), ignore_index=True)
    df = df.rename(columns={"patient number": "patient", "Date": "date", "Arrival": "arr",
                            "Departure": "dep", "Visited by": "nurse", "area": "area"})
    df["date"] = df["date"].map(_to_date)
    df["arr"] = df["arr"].map(_to_minutes)
    df["dep"] = df["dep"].map(_to_minutes)
    df["patient"] = pd.to_numeric(df["patient"], errors="coerce")
    df = df[(df["patient"].fillna(0) != 0) & df["date"].notna() & df["arr"].notna()].copy()  # line 2
    df["patient"] = df["patient"].astype(int)
    df["dur"] = df["dep"] - df["arr"]                                                       # line 3
    bad = df["dep"].isna() | (df["dur"] < prm.min_dur) | (df["dur"] > prm.max_dur)
    df.loc[bad, "dur"] = np.nan                                                             # line 4, A9
    df["weekday"] = df["date"].dt.weekday
    return df[["patient", "area", "date", "weekday", "arr", "dep", "dur", "nurse"]]


def build_visits(rows: pd.DataFrame, prm: DataParams) -> pd.DataFrame:
    """Lines 5 to 7: rows with the same (patient, date) and arrivals at most 10 min apart form one visit."""
    rows = rows.sort_values(["patient", "date", "arr"]).reset_index(drop=True)
    new_visit = (
        (rows["patient"] != rows["patient"].shift())
        | (rows["date"] != rows["date"].shift())
        | (rows["arr"] - rows["arr"].shift() > prm.visit_gap)
    )
    rows["vid"] = new_visit.cumsum()
    v = rows.groupby("vid").agg(
        patient=("patient", "first"), area=("area", "first"), date=("date", "first"),
        weekday=("weekday", "first"), arr=("arr", "min"), dur=("dur", "median"),
        ncg=("nurse", "nunique"),
    ).reset_index(drop=True)
    b1, b2, b3 = prm.slot_bounds
    v["slot"] = np.select([v["arr"] < b1, v["arr"] < b2, v["arr"] < b3],
                          ["morning", "midday", "afternoon"], "evening")
    return v


def build_jobs(visits: pd.DataFrame, prm: DataParams) -> tuple[list[Job], pd.DataFrame]:
    """Lines 8 to 17: regular slots become jobs."""
    ndays = visits.groupby("weekday")["date"].nunique()   # number of days with weekday d in the data set
    # nodes: one node per patient (A6: jobs of the same patient have travel time 0)
    pat_area = visits.groupby("patient")["area"].agg(lambda s: s.mode().iat[0])
    pat_area = pat_area[pat_area.isin(AREA_CENTERS)]  # rows with area "0" are dropped
    patients = sorted(pat_area.index)
    loc_of = {p: i + 1 for i, p in enumerate(patients)}

    jobs: list[Job] = []
    for (i, d, g), grp in visits[visits["patient"].isin(loc_of)].groupby(["patient", "weekday", "slot"]):
        freq = grp["date"].nunique() / ndays[d]
        if freq < prm.regular_freq:                                          # A7
            continue
        dur = grp["dur"].dropna()
        p = int(round(dur.median())) if len(dur) else prm.fallback_dur       # A9
        # A8, I8: window covers the whole visit: a = 10th percentile of the arrivals,
        # b = 90th percentile of the visit ends (arrival + duration, median p if invalid)
        ends = grp["arr"] + grp["dur"].fillna(p)
        # relaxed to the previous / next quarter hour (I8); t = 0 is 08:00, so multiples of 15
        r = prm.tw_round
        a = max(0, int(math.floor(grp["arr"].quantile(prm.tw_low) / r)) * r)
        b = min(HORIZON, int(math.ceil(ends.quantile(prm.tw_high) / r)) * r)
        b = max(b, min(HORIZON, a + p))                                      # visit must fit
        a = min(a, b - p)
        q = 2 if (grp["ncg"] >= 2).mean() >= prm.double_share else 1        # A10
        jobs.append(Job(len(jobs), int(i), int(d), g, loc_of[i], a, b, p, q))

    nodes = pd.DataFrame({"node": [0] + [loc_of[p] for p in patients],
                          "patient": [0] + patients,
                          "area": [DEPOT_AREA] + [pat_area[p] for p in patients]})
    return jobs, nodes


# ------------------------------------------------------------ Travel times
KM_PER_DEG = 111.0  # length of one degree of latitude in km


def _road_km(nodes: pd.DataFrame, prm: DataParams) -> np.ndarray:
    """Road distance between all nodes (I1): straight line * detour factor.

    The straight line uses Pythagoras on a locally flat map; for distances below 5 km
    the curvature of the earth is negligible. One degree of longitude is cos(lat) shorter.
    """
    la, lo = nodes["lat"].to_numpy(), nodes["lon"].to_numpy()
    # Cosine correction: going north/south, one degree is always about 111 km.
    # Going east/west it is not, because the lines of longitude get closer togehter towards the poles (111 km at the equator, 0 km at the pole). In between, one degree east/west is
    # 111 km * cos(latitude). In Oeiras (about 38.7 deg north) cos is about 0.78, so one degree east/west is only about 87 km. Without the cos, every east/west distance would come out
    # about 28 percent too long. The area is only a few km wide, so the mean latitude is good enought.
    dy = (la[:, None] - la[None, :]) * KM_PER_DEG
    dx = (lo[:, None] - lo[None, :]) * KM_PER_DEG * math.cos(math.radians(la.mean()))
    return np.sqrt(dx ** 2 + dy ** 2) * prm.detour


def random_addresses(nodes: pd.DataFrame, prm: DataParams) -> pd.DataFrame:
    """Line 18 (A11, I2): random point in a circle around the area center, depot at fixed coordinates."""
    rng = np.random.default_rng(prm.seed)
    lat, lon = [], []
    for _, row in nodes.iterrows():
        if row["node"] == 0:
            lat.append(DEPOT[0]); lon.append(DEPOT[1]); continue
        c_lat, c_lon = AREA_CENTERS[row["area"]]
        rad = prm.addr_radius_km * math.sqrt(rng.random())
        ang = rng.random() * 2 * math.pi
        lat.append(c_lat + rad * math.cos(ang) / KM_PER_DEG)
        # Same cosine correction as in _road_km, just the other way round (km -> degrees):
        # one degree east/west is shorter than 111 km here, so we divide by 111 * cos(latitude).
        # Without it the 600 m circle would be about 28 % too wide east/west (an ellipse).
        lon.append(c_lon + rad * math.sin(ang) / (KM_PER_DEG * math.cos(math.radians(c_lat))))
    nodes = nodes.copy()
    nodes["lat"], nodes["lon"] = lat, lon
    return nodes


def travel_matrices(nodes: pd.DataFrame, prm: DataParams) -> tuple[np.ndarray, np.ndarray]:
    """Lines 19 to 21. I1: straight-line distance * detour factor / speed instead of OSRM.

    The matrices are therefore symmetric. With real OSRM data, simply replace this
    function; the rest of the code only expects two (n+1)x(n+1) arrays.
    """
    dist = _road_km(nodes, prm)
    walk = np.ceil(dist / prm.walk_speed_kmh * 60)
    car = np.ceil(dist / prm.car_speed_kmh * 60) + prm.park_time                       # line 20
    np.fill_diagonal(walk, 0); np.fill_diagonal(car, 0)
    area = nodes["area"].to_numpy()
    same = area[:, None] == area[None, :]
    car = np.where(same, np.minimum(car, walk), car)                                    # line 21, A12
    return car.astype(np.int32), walk.astype(np.int32)


def drive_matrix(nodes: pd.DataFrame, prm: DataParams) -> np.ndarray:
    """Pure driving time without parking (I10: dropping off / picking up a passenger needs no parking)."""
    drive = np.ceil(_road_km(nodes, prm) / prm.car_speed_kmh * 60)
    np.fill_diagonal(drive, 0)
    return drive.astype(np.int32)


def mean_nn_travel(locs, tau_car, tau_walk, car_share: float, k: int = 3) -> float:
    """Line 22: mean travel time to the k nearest neighbors, mode mix car_share."""
    locs = sorted(set(locs))
    if len(locs) < 2:
        return 0.0
    vals = []
    for M in (tau_car, tau_walk):
        sub = M[np.ix_(locs, locs)].astype(float)
        np.fill_diagonal(sub, np.inf)
        kk = min(k, len(locs) - 1)
        vals.append(np.sort(sub, axis=1)[:, :kk].mean())
    return car_share * vals[0] + (1 - car_share) * vals[1]


# -------------------------------------------------------------- Demand r[d,t]
def slots_overlapping(lo: float, hi: float) -> list[int]:
    """Slots t (0-based, [30t, 30t+30)) that intersect the interval [lo, hi]."""
    t0 = max(0, int(lo // SLOT_LEN))
    t1 = min(N_SLOTS - 1, int(math.ceil(hi / SLOT_LEN)) - 1)
    return list(range(t0, max(t0, t1) + 1))


def staffing_demand(jobs_by_day, tau_bar):
    """Lines 23 to 29 (A18)."""
    load = np.zeros((7, N_SLOTS))
    qmax = np.zeros((7, N_SLOTS), dtype=int)
    for d, J in jobs_by_day.items():
        for j in J:
            w = j.q * (j.p + tau_bar)
            ts = slots_overlapping(j.a, j.b)
            for t in ts:
                load[d, t] += w / len(ts)
                qmax[d, t] = max(qmax[d, t], j.q)
    r = np.ceil(load / SLOT_LEN).astype(int)
    return np.maximum(r, qmax)


# ------------------------------------------------------------------- Overall
def prepare(xlsx_path: str, prm: DataParams, n_nurses: int = 10, V: int = 4,
            shifts_per_week: int = 5) -> Prepared:
    rows = load_rows(xlsx_path, prm)
    visits = build_visits(rows, prm)
    jobs, nodes = build_jobs(visits, prm)
    nodes = random_addresses(nodes, prm)
    tau_car, tau_walk = travel_matrices(nodes, prm)
    # I4: |K_d| is unknown before step 1, so the average staffing 10 * 5 / 7 is used
    car_share = min(1.0, V / (n_nurses * shifts_per_week / 7))
    tau_bar = mean_nn_travel([j.loc for j in jobs], tau_car, tau_walk, car_share)
    by_day = {d: [j for j in jobs if j.day == d] for d in range(7)}
    r = staffing_demand(by_day, tau_bar)
    return Prepared(by_day, tau_car, tau_walk, r, tau_bar, nodes, drive_matrix(nodes, prm))


def jobs_frame(prep: Prepared) -> pd.DataFrame:
    rows = [vars(j) | {"weekday": DAYS[j.day]} for J in prep.jobs.values() for j in J]
    return pd.DataFrame(rows)
