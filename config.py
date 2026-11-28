"""Zentrale Parameter fuer alle Stufen.

Jede Zahl, die aus einer Annahme stammt, ist mit der Nummer aus dem Dokument
"POL Loesungsansatz Schichtplanung und Tourenplanung (Pseudocode)" markiert (A1 bis A20).
Annahmen, die erst bei der Implementierung dazugekommen sind, heissen I1, I2, ...
und sind in README.md gesammelt.
"""
from __future__ import annotations

from dataclasses import dataclass, field


# ---------------------------------------------------------------- Zeit (A1, A3)
HORIZON = 720                 # Minuten von 08:00 (t = 0) bis 20:00 (t = 720)       // A1
SLOT_LEN = 30                 # 30-min-Slots
N_SLOTS = HORIZON // SLOT_LEN # 24 Slots
DAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
SHIFTS = {"F": (0, 480), "S": (240, 720)}  # F 08:00 bis 16:00, S 12:00 bis 20:00  // A3


@dataclass
class DataParams:
    """Schritt 0."""
    min_dur: int = 3               # Dauer ausserhalb [3, 120] gilt als fehlerhaft    // A9
    max_dur: int = 120
    fallback_dur: int = 28         # globaler Median                                 // A9
    visit_gap: int = 10            # Zeilen gleicher (Patient, Datum) innerhalb 10 min = ein Besuch
    regular_freq: float = 0.5      # Slot regelmaessig ab 50 % der Wochentage        // A7
    tw_half: int = 30              # Zeitfenster Median +- 30 min                    // A8
    double_share: float = 0.5      # q = 2 ab 50 % Doppelbesuchen                    // A10
    # Tageszeit-Slots in Minuten ab 08:00: Morgen < 11:00, Mittag < 14:30, Nachmittag < 17:00
    slot_bounds: tuple = (180, 390, 540)
    beta: float = 1.2              # Puffer Personalbedarf                           // A18
    park_time: int = 5             # Parkzeit je Autofahrt                           // A12
    # ---- I1: synthetische Reisezeiten statt OSRM/Google Maps (siehe README)
    car_speed_kmh: float = 25.0    # mittlere Stadtgeschwindigkeit Auto              // I1
    walk_speed_kmh: float = 4.5    # Gehgeschwindigkeit                              // I1
    detour: float = 1.3            # Umwegfaktor Luftlinie -> Strasse               // I1
    addr_radius_km: float = 0.6    # Streuung der Zufallsadressen um das Gebietszentrum // A11, I2
    seed: int = 42                 # Zufallsadressen reproduzierbar


@dataclass
class ShiftParams:
    """Schritt 1."""
    n_nurses: int = 10                                     # A2
    n_min: int = 5                                         # A4
    n_max: int = 5                                         # A4
    c_u: float = 100.0                                     # Kosten Unterdeckung je Slot
    c_o: float = 1.0                                       # Kosten Ueberdeckung je Slot
    weekend_max: int | None = 1                            # (N4), None schaltet sie ab
    time_limit: int = 60                                   # Sekunden
    solver: str = "auto"                                   # "gurobi" | "cbc" | "highs" | "auto" (Gurobi, sonst CBC)
    # avail[k][d] = 0 fuer Urlaub oder Wunschfrei; None = alle verfuegbar
    avail: list | None = None


@dataclass
class SAParams:
    """Schritt 2, Ceschia et al. (2024) Tabelle 3 plus Anpassungen."""
    V: int = 4                     # Fahrzeuge                                       // A13
    w1: float = 1 / 3              # Reisezeit                                       // A16
    w2: float = 1 / 3              # Summe Verspaetung
    w3: float = 1 / 3              # max. Verspaetung
    w4: float = 1.0                # Ueberstunden (zu kalibrieren)
    T0: float = 6.11
    Tf: float = 0.13
    alpha: float = 0.9863
    rho: float = 0.063
    sigma_SP: float = 0.04
    sigma_IRS: float = 0.04
    sigma_CM: float = 0.04         # neue Nachbarschaft ChangeMode                   // A20
    I: int = 100_000               # A19 nennt 10^6; Standard hier kleiner fuer schnelle Testlaeufe (I3)
    ref_travel: float = 18.0       # Referenz-Reisezeit fuer die T-Skalierung        // A19
    initial_sorted: bool = False   # Startpermutation zufaellig (Ceschia) oder nach a[j]


@dataclass
class MainParams:
    """Schritt 3."""
    theta_tard: float = 15.0       # max. Verspaetung je Job in min
    theta_OT: float = 30.0         # Ueberstunden je Kraft in min
    max_iter: int = 5              # 1 = reines Sequenzverfahren
    runs: int = 3                  # SA-Laeufe je Tag (Ceschia: 10)
    workers: int = 1               # >1 = Tage parallel mit multiprocessing


@dataclass
class Params:
    data: DataParams = field(default_factory=DataParams)
    shift: ShiftParams = field(default_factory=ShiftParams)
    sa: SAParams = field(default_factory=SAParams)
    main: MainParams = field(default_factory=MainParams)
