# APOIO SAD: Shift and Route Planning (first draft)

Python implementation of a two-stage planning approach for the home care service (SAD) of APOIO: first the weekly
shift plan for the 10 caregivers, then the daily routes. The approach and all assumptions are described below.

| File | Content |
| --- | --- |
| `config.py` | all parameters, each with a reference to its assumption (A1 to A20, I1 to I13, see below) |
| `step0_data.py` | Step 0: read the Excel file, build visits and jobs, random addresses, travel times, demand r[d,t] |
| `step1_shifts.py` | Step 1: shift planning MILP (Z1), (N1) to (N4) with PuLP |
| `step2_sa.py` | Step 2: DECODE, INITIAL, RANDOM_MOVE (MP, SP, IRS, CM, AR), multi-neighborhood SA, car sharing |
| `main.py` | Step 3: overall procedure with feedback loop, output to `results/`, then the HTML visualization |
| `data_visualization.py` | creates `results/routes.html` and `results/travel_matrix.html`: Gantt chart per day (caregiver view / patient view), shift plan, map of patient locations on OpenStreetMap |

## Approach

The week (Monday to Sunday, 08:00 to 20:00) is planned in two stages that are coupled by a feedback loop.

**Step 0: data preparation** (`step0_data.py`). The visit records (`registos seniorbiz`, February to May 2026) are turned into
regular **jobs** per weekday: one job per (patient, weekday, time of day) that occurs on at least half of the matching weekdays (A7),
with a time window, a service duration and the number of caregivers needed (1, or 2 for a simultaneous double visit). Every patient
gets a random address in their area (A11), from which car and walking travel times are computed (A12, I1). Finally the
**staffing demand** r[d,t] (caregivers needed per day d and 30-minute slot t) is derived from the workload of the jobs (A18).

**Step 1: shift planning** (`step1_shifts.py`). A small MILP decides which caregiver works which shift on which day
(x[k,d,s] = 1 if caregiver k works shift s on day d). Shifts: M (morning, 08:00 to 16:00) and A (afternoon, 12:00 to 20:00).
u[d,t] and o[d,t] are the under- and overstaffing in slot t, cov[s,t] = 1 if shift s covers slot t.

```
(Z1)  min  Σ_d Σ_t ( c_u · u[d,t] + c_o · o[d,t] )              c_u = 100, c_o = 1
(N1)  Σ_s x[k,d,s] ≤ avail[k,d]                    ∀ k, d       at most one shift per day (0 = vacation / day off)
(N2)  Σ_k Σ_s cov[s,t] · x[k,d,s] + u[d,t] − o[d,t] = r[d,t]   ∀ d, t       demand coverage
(N3)  n_min ≤ Σ_d Σ_s x[k,d,s] ≤ n_max             ∀ k          shifts per week (contract, A4)
(N4)  Σ_{d ∈ Sat, Sun} Σ_s x[k,d,s] ≤ 1            ∀ k          at most one weekend shift (fair distribution, optional)
```

Because u[d,t] absorbs every gap, the model is feasible whenever (N3) fits the availabilities; if not, (N4) is dropped first and
then n_min is lowered (both are logged in `kpis.json`).

**Step 2: route planning** (`step2_sa.py`). For each day, the caregivers scheduled in step 1 get routes: which caregiver visits
which job, in which order, and with which transport mode. Solved with the multi-neighborhood simulated annealing (SA) of
Ceschia et al. (2024) for home health care routing. A solution consists of a global job order Pi, the caregiver(s) Theta[j] of
every job, the transport mode mu[k] of every caregiver and the car-sharing assignment (I10). A decoder turns it into routes:
every caregiver starts at the depot at the start of their shift, visits their jobs in the order of Pi (waiting if they arrive before
the time window opens) and returns to the depot. The objective is

```
f = w1·travel time + w2·total tardiness + w3·max. tardiness + w4·overtime
    + w_walk·walking minutes above the limit (I11) + w_wait·waiting time (I12) + w_cont·visits outside the core team (I13)
```

Neighborhoods: MovePatient (MP, move a job to another position and/or other caregivers), SwapPatients (SP), InRouteSwap (IRS),
plus ChangeMode (CM, A20) and AssignRide (AR, I10).

**Step 3: feedback loop** (`main.py`). A day is critical where a job is more than `theta_tard = 15` min late, a caregiver works more
than `theta_OT = 30` min overtime, or a job has fewer eligible caregivers than it needs. In every critical slot, r[d,t] is increased
by 1 and step 1 is solved again. The loop stops when nothing is critical or after `max_iter` rounds; the round with the lowest total
route cost f is kept. If understaffing remains in step 1 even then, 10 caregivers are not enough for the demand.

## Installation

The code needs a few packages (PuLP, pandas, NumPy, openpyxl). Install them in a **virtual environment** (`.venv`) inside the project folder. The `.venv` folder is not part of the repository (see `.gitignore`), so everyone who clones the project has to create it once:

```bash
git clone https://github.com/Paulsbmgs/PoL.git
cd PoL
python3 -m venv .venv                          # create the virtual environment (once)
source .venv/bin/activate                      # activate it (macOS / Linux)
# .venv\Scripts\activate                       # activate it (Windows)
pip install -r requirements.txt                # install the packages into .venv
```

Activate the environment again in every new terminal (`source .venv/bin/activate`); the prompt then starts with `(.venv)`. In VS Code, select `.venv` once via "Python: Select Interpreter". Without the activated `.venv`, Python reports errors such as `No module named 'pulp'`.

Python 3.9 or newer. Important: `pulp<3`, because PuLP 4 no longer ships the CBC solver.
Gurobi (`gurobipy`) is optional; without it, the code uses CBC.

## Usage

```bash
python main.py                                   # quick test run, approx. 1 to 3 minutes
python main.py --iters 1000000 --runs 10         # settings according to A19 and Ceschia
python main.py --max-iter 1                      # without feedback loop
python data_visualization.py                     # re-render the HTML only (main.py already does this) and open it
```

### Main parameters of `main.py`

The parameters are nested, from the outside to the inside:

```
--max-iter  feedback rounds: shift plan -> routes -> adjust demand
 └─ 7 days   (--workers = how many days are computed at the same time)
     └─ --runs   independent SA runs per day, the best one is kept
         └─ --iters (I)   iterations (neighborhood moves) within one SA run
```

| Option | Default | What it controls |
| --- | --- | --- |
| `--max-iter` | 5 | Number of feedback rounds. Each round solves the shift plan (step 1) and the routes (step 2); afterwards the demand `r[d,t]` is increased by 1 in every critical slot (step 3). The loop stops early when there are no critical slots left. The output is the iteration with the **lowest total route cost f** (sum over the 7 days), not necessarily the last one. `1` = no feedback loop. |
| `--runs` | 3 | Number of independent SA runs per day, each with a different seed. The cheapest solution is kept. More runs increase the chance of a good solution (Ceschia et al. use 10). |
| `--iters` (I) | 100,000 | Length of one SA run, measured in moves (MovePatient, SwapPatients, InRouteSwap, ChangeMode). More iterations = more thorough search, longer runtime (A19 suggests 10^6). |
| `--workers` | number of logical CPUs (`os.cpu_count()`) | Number of processes. The 7 days are independent and can be computed in parallel. Only affects the runtime, not the result; more than 7 brings no benefit. |

Worst-case effort: `max-iter × 7 days × runs × I` SA moves, with the defaults 5 × 7 × 3 × 100,000 ≈ 10.5 million.
`I` and `runs` improve the routes for a given shift plan, `max-iter` improves the interplay between shift plan and routes.

Further options: `--solver auto|gurobi|cbc` (MILP solver for step 1), `--no-n4` (disable the weekend constraint N4), `--no-viz` (skip the HTML visualization), `--xlsx` (input file), `--out` (output folder, default `results/`).

**Reproducibility:** all random decisions use fixed seeds. The random addresses use `seed = 42` (`config.py`), each SA run uses the seed `1000 × feedback round + run` (1001, 1002, 1003, 2001, …). With the same input, parameters and solver, every call of `main.py` therefore returns exactly the same solution, independent of `--workers`.

## Output in `results/`

* `shift_plan.csv`: caregiver x day with M (morning shift), A (afternoon shift) or off
* `routes.csv`: visits per day and caregiver in route order, with transport mode, `ride_with` (driver who drops off and picks up this walker, I10), time window, start, end, tardiness
* `kpis.json`: selected iteration (`selected_iter`), understaffing U (against the raised demand of that iteration and `understaffing_U_original` against the original demand), history of the feedback loop (per iteration: U, U_original, critical slots, total cost), KPIs per day (travel time, tardiness, overtime, waiting time, utilization, cars)
* `jobs.csv`, `nodes.csv`: intermediate results of step 0; `demand_r_final.csv`: demand r[d,t] used for the selected shift plan
* `routes.html`, `travel_matrix.html`: visualization, written automatically at the end of `main.py` (via `data_visualization.render`)

## Modeling assumptions (A1 to A20)

These are the basic assumptions of the model. They are marked in the code with the comment `// A..`. Values marked "to be
calibrated" are starting points for experiments.

| No. | Assumption | Reason and data basis |
| --- | --- | --- |
| A1 | Planning horizon: one week, Monday to Sunday. Time in minutes from 08:00 (t = 0) to 20:00 (t = 720), divided into 24 slots of 30 min. | Operating hours of the service. |
| A2 | 10 equally qualified caregivers; everyone may take every visit. | The task names 10 caregivers. The data contain 15 caregiver codes (A to O), probably due to turnover and substitutes. |
| A3 | Two shifts, M (08:00 to 16:00) and A (12:00 to 20:00), at most one shift per caregiver and day. | Given shift model. The rest between an A shift and an M shift the next day is 12 h, more than the legal 11 h, so no separate rest constraint is needed. |
| A4 | 40 h contract per week, i.e. exactly 5 shifts per caregiver (`n_min = n_max = 5`). | Data: 4.3 to 5.6 working days per caregiver and week. Adjustable in `config.py`. |
| A5 | Breaks are not modeled. | Possible extension: a pseudo-job "break" (30 min, window 12:00 to 14:30) without travel time. |
| A6 | Every visit of a patient on a day is its own job with its own time window; two jobs of the same patient are at the same location (travel time 0). | Ceschia et al. allow only one time window per patient, but on about 37 % of the patient days there are 2 or more visits. |
| A7 | A visit slot (patient, weekday, time of day) is regular if it occurs on at least 50 % of the matching weekdays in the data. Time of day: morning before 11:00, midday before 14:30, afternoon before 17:00, otherwise evening. | Yields about 60 jobs per weekday and 27 per weekend day, close to the observed daily numbers. |
| A8 | Time windows are derived from the observed visit times, since the data contain no agreed windows. The original rule (median arrival ± 30 min) was replaced by percentiles, see I8. | The standard deviation of the arrival time per patient and slot is about 27 min (median). |
| A9 | Service duration p_j = median of (departure − arrival) per patient and slot; fallback 28 min (global median). Durations outside 3 to 120 min are discarded. | 2,674 of 7,840 rows have no departure; durations above 120 min are treated as a forgotten check-out. |
| A10 | q_j = 2 (simultaneous double visit) if at least 50 % of the visits of the slot were made by 2 caregivers at the same time, otherwise q_j = 1. | 9 patients have a double-visit share above 50 % (bedridden). Sequential double visits are not needed. |
| A11 | Addresses: a random, realistic home address in the patient's area (see I2). Depot = APOIO headquarters. | Required by the task (data protection). |
| A12 | Travel times by car (plus `park_time = 4` min for parking) and on foot. Park-and-walk: between two locations in the same area, a car caregiver walks if that is faster. The walk back to the parked car is neglected. | The task mentions driving, walking and parking. Neglecting the way back to the car is an approximation; it makes car routes slightly too short when a caregiver walks a leg and then drives on. |
| A13 | At most V = 4 caregivers per day use a car; a car stays with the same caregiver for the whole day. All others walk (or ride along, I10). | 4 vehicles available. Morning and afternoon shifts overlap from 12:00 to 16:00, so handing a car over is not possible. |
| A14 | Every route starts at the depot at the start of the shift and ends there. Returning after the end of the shift counts as overtime (soft, penalized). | Ceschia et al. have no shift ends; all caregivers start at t = 0. |
| A15 | Caregiver k is eligible for job j if the shift allows the visit: e_k ≤ b_j − p_j (the visit can start early enough to end within the window) and a_j + p_j ≤ l_k. | Prevents, for example, assigning an evening visit to a morning shift. Replaces the skill compatibility of Ceschia et al. |
| A16 | Tardiness is soft; starting a visit before a_j is not allowed (the caregiver waits). Weights w1 = w2 = w3 = w4 = 1/4 (travel time, total tardiness, max. tardiness, overtime; to be calibrated). | Ceschia et al. use w1 = w2 = w3 = 1/3 without overtime; the overtime term was added with the same weight. |
| A17 | All data are deterministic; absences, cancellations and breakdowns are not considered. | Disruptions are a separate part of the project (challenge 2). |
| A18 | Staffing demand for step 1: workload of a job = q_j · (p_j + mean travel time), spread evenly over its time window into 30-min slots; r[d,t] = ⌈workload / 30⌉ (no safety buffer). | Simple, transparent coupling of the two stages; errors of the estimate are corrected by the feedback loop. A buffer of 1.2 was tested and removed: it inflated the weekday peaks, pulled a shift away from Sunday and left 50 min overtime per week instead of 0 at practically the same route cost. |
| A19 | SA parameters (T0 = 6.11, Tf = 0.13, alpha, rho, neighborhood probabilities) from Ceschia et al., Table 3, used unchanged (I7). Nominal I = 10^6 iterations per run. | 10^6 instead of their 10^8 because of Python; our instances with about 65 jobs are small. |
| A20 | New neighborhood ChangeMode (CM, `sigma_CM = 0.04`, to be calibrated): one car caregiver gives the car to a walker. | Needed for the choice of transport mode, which Ceschia et al. do not model. |

## Implementation assumptions (I1 to I13)

The following assumptions were added during implementation (marked `// I..` in the code):

| No. | Assumption | Reason |
| --- | --- | --- |
| I1 | Synthetic travel times instead of OSRM or Google Maps: straight-line distance (Pythagoras on a flat map, enough below 5 km) x 1.3 detour factor, car 25 km/h plus 4 min parking (A12), walking 4.8 km/h. The matrices are therefore symmetric. | No network access to a routing service required. To replace, only swap `travel_matrices()` in `step0_data.py`. |
| I2 | Area centers (Algés, Linda-a-Velha, Carnaxide, Outurela, Barronhos) = place locations from OpenStreetMap (Nominatim); random address within a radius of 0.6 km. Depot = APOIO headquarters (38.7241, −9.2237), coordinates taken from Google Maps. | Random addresses are required for data protection (A11); the coordinates are approximations and should be checked. |
| I3 | Default I = 100,000 SA iterations and 3 runs per day instead of 10^6 and 10. | A run with 10^6 takes about 25 s per day in Python; less is enough for testing. Adjustable via `--iters` and `--runs`. |
| I4 | For tau_bar in step 0, the average staffing of 10 x 5 / 7 ≈ 7.1 caregivers is used, i.e. a car share of 4 / 7.1. | K_d is not yet known before step 1. In step 2, tau_bar is recalculated per day with the actual K_d. |
| I5 | One job per (patient, weekday, time of day); several visits of the same patient in the same time-of-day slot on one day become one job. Rows with area "0" are dropped. | Follows from A7; affects only individual cases. |
| I6 | A move that is rejected (infeasible or null move) is redrawn up to 20 times; after that, the iteration counts as used. | Ceschia et al. do not specify whether rejected moves count as an iteration. |
| I7 | The temperatures T0 = 6.11 and Tf = 0.13 are taken **unchanged** from Ceschia et al. (no rescaling). | The travel times between the patients of our instances are of the same order of magnitude as the distances in the benchmark instances on which Ceschia et al. tuned these temperatures (Sec. 6.2, Table 1); the mean travel time over all pairs of job locations is about 20 min on weekdays. The calibration test I9 confirms that the original values lie in the optimal range. |
| I8 | Time window [a_j, b_j] covers the **whole visit**: a_j = 10th percentile of the observed arrival times, b_j = 90th percentile of the observed visit ends (arrival + duration), per (patient, weekday, slot), then relaxed to quarter hours (start rounded down, end rounded up, `tw_round = 15`) and clipped to 08:00 to 20:00 (instead of median arrival ± 30 min, A8). Tardiness = max(0, start + p_j − b_j); a caregiver is eligible if e_k ≤ b_j − p_j. Parameters `tw_low`, `tw_high`, `tw_round` in `config.py`. | The window follows the actual spread of past visits: regular patients get narrow windows, irregular ones wider windows. Quarter hours match how visits are usually agreed with patients. Width: median 90 min, range 30 to 240 min; slack b_j − a_j − p_j: median 62 min, at least 15 min. |
| I9 | **Calibration test of the temperature:** with a fixed shift plan, T0 and Tf were multiplied by a common factor between 0.04 and 8 relative to the original values (Mon to Fri, I = 10^5, 5 to 15 seeds per value). | The objective is flat for temperatures between about 0.75 and 1.5 times the original values (weekly cost Mon to Fri 1,134 to 1,171, original values 1,155 ± 11); clearly colder or hotter settings are 3 to 5 % worse. With I = 10^6, 0.75 and 1.5 times the original values were equally good (984 and 987), 0.4 and 3 times were about 4 % worse. Increasing I from 10^5 to 10^6 improves the objective by about 13 %, much more than any temperature choice. |
| I10 | **Car sharing (drop-off and pick-up):** a car driver can take up to `ride_cap = 3` walkers of the **same shift**. At the start of the shift he drives them from the depot to their first patient (in the order of their first job), then starts his own route from the last drop point. After his last visit he collects them (in the order they finish, waiting if necessary) and drives everyone back to the depot. Stops need `drop_time = 1` min and no parking (pure driving time `tau_drive`). In between, riders walk. New neighborhood AssignRide (`sigma_AR = 0.04`): assign a walker to a driver or remove the ride; ChangeMode hands the riders to the new driver if he works the same shift. The driver's detour and the riders' time in the car count as travel time; waiting for the pick-up can cause overtime. `sigma_AR = 0` disables car sharing. | Asked for as an extension; rides only at the start and end of a shift keep the synchronization simple (rides during the shift, i.e. transfers, would couple routes like double visits and are left as an outlook). Test (`--max-iter 1 --runs 3`): objective −8.8 %, travel time 3,209 → 2,902 min/week, overtime 42 → 38, tardiness 57 → 64 min; about 16 rides per week, none at the weekend (≤ 4 caregivers, everyone has a car). |
| I11 | **Maximum walking time per leg:** `max_walk = 20` min. Every walking minute above it adds `w_walk = 10` to the objective (soft constraint; at w1 = 1/4 one minute above the limit costs as much as 40 travel minutes). Applies to all legs of walkers, including the way from and to the depot unless they ride (I10). Reported as `walk_excess` in `kpis.json`. | Without the limit, car sharing produced walks of up to 27 min between areas. A penalty instead of a hard constraint keeps the SA able to move through infeasible intermediate solutions. Test: `walk_excess` = 0, longest walk 18 min, travel time 2,902 → 2,925 min/week. |
| I12 | **Waiting time (idle time within a route) as a soft constraint:** every waiting minute adds `w_wait = 1/8` to the objective (half the travel weight w1; `w_wait = 0` disables it). Counted: arriving before the time window opens, waiting for the partner of a double visit, and at the car-sharing pick-up the driver waiting for a rider or a rider waiting for the driver (I10). Idle time after the last visit is not penalized: whoever finishes early can go home, and who that is is largely arbitrary. Reported as `wait_total` and `wait_per_nurse` in `kpis.json`. | Asked for as an extension. `w_wait` < w1 so the SA does not make detours just to avoid waiting, and `w_wait` < w2 so it does not arrive late instead of early. The penalty makes the SA pack jobs onto fewer caregivers, so idle time moves to the end of their shifts. Part of the waiting is structural (time windows clustered in the morning) and can only be reduced by the shift plan (step 1). Test (`--max-iter 1 --runs 3`): waiting time 8,667 → 2,801 min/week (−68 %), travel time 2,970 → 3,408, tardiness 46 → 106 min (max. 31 unchanged), overtime 38 → 50 min. |
| I13 | **Continuity of care (patients preferably always see the same caregivers) as a soft constraint:** pass 1 solves the week as before. For each patient, the `cont_pool = 3` caregivers with the most visits in pass 1 form the patient's core team. Pass 2 solves every day again (still in parallel) and adds `w_cont = 2` per visit by a caregiver outside the core team (= 8 travel minutes at w1 = 1/4). Pass 2 starts from the pass-1 solution at `cont_t0 = 0.3` x T0, and the pass-1 solution is kept if it stays cheaper. `w_cont = 0` disables pass 2. Reported as `caregivers_per_patient` (mean/max distinct caregivers per week) and `core_team_share` in `kpis.json`, `foreign_visits` per day. | Asked for as an extension. The days are solved independently, so continuity over the week needs a reference; a core team from pass 1 keeps the days parallel (solving Mon → Sun sequentially would lose that and bias the plan towards Monday). Three people because each caregiver works about 5 days and double visits need two. If no core-team member works on a day, every assignment pays the same penalty, so it does not distort the search (34 of 397 caregiver visits per week are unavoidably foreign). Pass 2 from scratch never beat the pass-1 solution (run-to-run SA noise is larger than the penalty), hence the reheated warm start. Test (`--max-iter 1 --runs 3`): caregivers per patient 4.78 → 4.45 (max 9), core-team share 66.5 → 70.5 %, travel time 3,408 → 3,445, waiting 2,801 → 2,537, tardiness 106 → 104, overtime 50 → 50. With `w_cont = 5`: 4.05 (max 8), 76 %, but tardiness 136 and overtime 66. Runtime about +30 %. A true weekly SA is left as an outlook. |

## First observations from the test run

* Step 0 yields 58 to 65 jobs on weekdays (5 to 7 double visits) and 27 per day at the weekend. This is close to the 60 to 67 visits per weekday and about 27 per weekend day observed in the data.
* The demand r[d,t] has a clear peak on weekdays around 13:00 (up to 11 caregivers in one slot). Step 1 leaves 8 slots understaffed, all of them in this midday peak.
* Step 2 finds routes with little tardiness (20 min per week, at most 6 min per visit) and almost no overtime (12 min per week). Weekends are staffed with 4 caregivers each and have neither tardiness nor overtime.
* The feedback loop stops after the first iteration because there are no critical slots. With n_min = n_max = 5 there are exactly 50 shifts per week, so a higher demand can only move shifts, not add staff; the remaining midday understaffing therefore cannot be removed with 10 caregivers.

## Next steps

* Integrate real travel times (OSRM) and check the area coordinates
* Benchmark: evaluate the observed plan from the data (same weekday) with the same objective function
* Calibrate parameters (w4, sigma_CM) and use delta evaluation or numba for 10^6 iterations
* Visualization: written by `main.py` at the end of every run; `python3 data_visualization.py` re-renders it and opens it in the browser (map tiles are downloaded once to `map_cache/`)
