# APOIO SAD: Shift and Route Planning (first draft)

Python implementation of the document "POL Lösungsansatz Schichtplanung und Tourenplanung (Pseudocode)".
The files correspond to algorithms 0 to 3 in that document.

| File | Content |
| --- | --- |
| `config.py` | all parameters, each with a reference to its assumption (A1 to A20, I1 to I11) |
| `step0_data.py` | ALGORITHM 0: read the Excel file, build visits and jobs, random addresses, travel times, demand r[d,t] |
| `step1_shifts.py` | ALGORITHM 1: MILP (Z1), (N1) to (N4) with PuLP |
| `step2_sa.py` | Step 2: DECODE, INITIAL, RANDOM_MOVE (MP, SP, IRS, CM, AR), multi-neighborhood SA, car sharing |
| `main.py` | ALGORITHM 3: overall procedure with feedback loop, output to `results/` |
| `data_visualization.py` | creates `results/routes.html`: Gantt chart per day (caregiver view / patient view), shift plan, map of patient locations on OpenStreetMap |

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

Python 3.9 or newer. Important: `pulp<3`, because PuLP 4 no longer ships the CBC solver
(the code then falls back to HiGHS, which has to be installed separately).

## Usage

```bash
python main.py                                   # quick test run, approx. 1 to 3 minutes
python main.py --iters 1000000 --runs 10        # settings according to A19 and Ceschia
python main.py --max-iter 1                      # without feedback loop
python data_visualization.py                     # HTML visualization of the results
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

Further options: `--beta` (buffer for the staffing demand, A18), `--solver auto|gurobi|cbc|highs` (MILP solver for step 1), `--no-n4` (disable the weekend constraint N4), `--xlsx` (input file), `--out` (output folder, default `results/`).

**Reproducibility:** all random decisions use fixed seeds. The random addresses use `seed = 42` (`config.py`), each SA run uses the seed `1000 × feedback round + run` (1001, 1002, 1003, 2001, …). With the same input, parameters and solver, every call of `main.py` therefore returns exactly the same solution, independent of `--workers`.

## Output in `results/`

* `shift_plan.csv`: caregiver x day with M (morning shift), A (afternoon shift) or off
* `routes.csv`: visits per day and caregiver in route order, with transport mode, `ride_with` (driver who drops off and picks up this walker, I10), time window, start, end, tardiness
* `kpis.json`: selected iteration (`selected_iter`), understaffing U (against the raised demand of that iteration and `understaffing_U_original` against the original demand), history of the feedback loop (per iteration: U, U_original, critical slots, total cost), KPIs per day (travel time, tardiness, overtime, waiting time, utilization, cars)
* `jobs.csv`, `nodes.csv`: intermediate results of step 0; `demand_r_final.csv`: demand r[d,t] used for the selected shift plan
* `routes.html`: visualization, created by `data_visualization.py`

## Additional implementation assumptions (I1 to I11)

The assumptions A1 to A20 from the document are marked in the code with the comment `// A..`. The following were added during implementation:

| No. | Assumption | Reason |
| --- | --- | --- |
| I1 | Synthetic travel times instead of OSRM or Google Maps: straight-line distance x 1.3 detour factor, car 25 km/h plus 5 min parking, walking 4.5 km/h. The matrices are therefore symmetric. | No network access to a routing service required. To replace, only swap `travel_matrices()` in `step0_data.py`. |
| I2 | Area centers (Algés, Linda-a-Velha, Carnaxide, Outurela, Barronhos) = place locations from OpenStreetMap (Nominatim); random address within a radius of 0.6 km. Depot = APOIO headquarters (38.7241, −9.2237), coordinates taken from Google Maps. | A11 requires random addresses; the coordinates are approximations and should be checked. |
| I3 | Default I = 100,000 SA iterations and 3 runs per day instead of 10^6 and 10. | A run with 10^6 takes about 25 s per day in Python; less is enough for testing. Adjustable via `--iters` and `--runs`. |
| I4 | For tau_bar in step 0, the average staffing of 10 x 5 / 7 ≈ 7.1 caregivers is used, i.e. a car share of 4 / 7.1. | K_d is not yet known before step 1. In step 2, tau_bar is recalculated per day with the actual K_d. |
| I5 | One job per (patient, weekday, time of day); several visits of the same patient in the same time-of-day slot on one day become one job. Rows with area "0" are dropped. | Follows from A7; affects only individual cases. |
| I6 | A move that is rejected (infeasible or null move) is redrawn up to 20 times; after that, the iteration counts as used. | The document does not specify whether rejected moves count as an iteration. |
| I7 | T0 and Tf are scaled with φ = mean travel time over **all pairs** of the day's job locations / 18 min (`tau_avg`), not with `tau_bar` (3 nearest neighbors) as in line 272 of the pseudocode. | Ceschia et al. (Sec. 6.2, Table 1) rescale with the *average distance between patients*; the 18 min reference is that measure for the Kummer instances. `tau_bar` (≈ 5 min) made φ ≈ 0.28 and the temperatures about 4 times too low; with `tau_avg` (≈ 20 min on weekdays) φ ≈ 1.1. Test (`--max-iter 1 --runs 3`): objective −3.2 % with I = 10^5 and −1.1 % with I = 10^6. |
| I8 | Time window [a_j, b_j] covers the **whole visit**: a_j = 10th percentile of the observed arrival times, b_j = 90th percentile of the observed visit ends (arrival + duration), per (patient, weekday, slot), then relaxed to quarter hours (start rounded down, end rounded up, `tw_round = 15`) and clipped to 08:00 to 20:00 (instead of median ± 30 min for the start, A8). Tardiness = max(0, start + p_j − b_j); a caregiver is eligible if e_k ≤ b_j − p_j. Parameters `tw_low`, `tw_high`, `tw_round` in `config.py`. | The window follows the actual spread of past visits: regular patients get narrow windows, irregular ones wider windows. Quarter hours match how visits are usually agreed with patients. Width: median 90 min, range 30 to 240 min; slack b_j − a_j − p_j: median 62 min, at least 15 min. |
| I9 | T0 and Tf are additionally multiplied by w1 / (1/3) (`ref_w1` in `config.py`). | Ceschia et al. tuned T0 = 6.11 and Tf = 0.13 for the travel weight w1 = 1/3. All cost differences Δf scale with the weights, so the temperature has to scale as well; otherwise e.g. w1 = 1/4 would make the search effectively 1/3 hotter. |
| I10 | **Car sharing (drop-off and pick-up):** a car driver can take up to `ride_cap = 3` walkers of the **same shift**. At the start of the shift he drives them from the depot to their first patient (in the order of their first job), then starts his own route from the last drop point. After his last visit he collects them (in the order they finish, waiting if necessary) and drives everyone back to the depot. Stops need `drop_time = 1` min and no parking (pure driving time `tau_drive`). In between, riders walk. New neighborhood AssignRide (`sigma_AR = 0.04`): assign a walker to a driver or remove the ride; ChangeMode hands the riders to the new driver if he works the same shift. The driver's detour and the riders' time in the car count as travel time; waiting for the pick-up can cause overtime. `sigma_AR = 0` disables car sharing. | Asked for as an extension; rides only at the start and end of a shift keep the synchronization simple (rides during the shift, i.e. transfers, would couple routes like double visits and are left as an outlook). Test (`--max-iter 1 --runs 3`): objective −8.8 %, travel time 3,209 → 2,902 min/week, overtime 42 → 38, tardiness 57 → 64 min; about 16 rides per week, none at the weekend (≤ 4 caregivers, everyone has a car). |
| I11 | **Maximum walking time per leg:** `max_walk = 20` min. Every walking minute above it adds `w_walk = 10` to the objective (soft constraint; at w1 = 1/4 one minute above the limit costs as much as 40 travel minutes). Applies to all legs of walkers, including the way from and to the depot unless they ride (I10). Reported as `walk_excess` in `kpis.json`. | Without the limit, car sharing produced walks of up to 27 min between areas. A penalty instead of a hard constraint keeps the SA able to move through infeasible intermediate solutions. Test: `walk_excess` = 0, longest walk 18 min, travel time 2,902 → 2,925 min/week. |

## First observations from the test run

* Step 0 yields 58 to 65 jobs on weekdays (5 to 7 double visits) and 27 per day at the weekend. This matches the values in the document.
* The demand r[d,t] has a clear peak on weekdays between 12:30 and 14:00 (up to 11 caregivers). Step 1 therefore leaves about 30 slots understaffed.
* On weekdays, step 2 finds routes with almost no tardiness and no overtime. On Sunday, with 3 caregivers, about 36 min of overtime occur.
* The feedback loop changes little: with n_min = n_max = 5 there are exactly 50 shifts per week, and (N4) limits the weekend. A higher r on Sunday can therefore hardly bring additional staff. This is exactly the case "10 caregivers are not enough" from the document, or a hint to reconsider (N4) or c_u.

## Next steps

* Integrate real travel times (OSRM) and check the area coordinates
* Benchmark: evaluate the observed plan from the data (same weekday) with the same objective function
* Calibrate parameters (beta, w4, sigma_CM) and use delta evaluation or numba for 10^6 iterations
* Visualization: run `python3 data_visualization.py` after `main.py` (map tiles are downloaded once to `map_cache/`)
