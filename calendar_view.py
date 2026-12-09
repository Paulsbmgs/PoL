"""Weekly calendar per caregiver as a standalone HTML file (only pandas and numpy required).

Usage (after python main.py):
    python calendar_view.py                  # writes results/calendar.html and opens it
    python calendar_view.py --dir results --no-open

Content: a calendar like Google Calendar with one column per weekday and one row per hour
(08:00 to 20:00). A drop-down selects the caregiver; the page then shows her shifts, her visits
(patient, area, time, double visit with whom), the travel between visits (car or on foot,
lift from a colleague) and a short weekly summary. Clicking a visit opens its details.
On a phone the week is shown as a list per day. The page can be printed.
"""
from __future__ import annotations

import argparse
import json
import os
import webbrowser

import numpy as np
import pandas as pd

from config import DAYS, SHIFTS, DataParams
from step0_data import drive_matrix, travel_matrices

HERE = os.path.dirname(os.path.abspath(__file__))
DROP_TIME = 1   # minutes a driver stops to drop off or pick up a colleague (I10)


def to_min(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def load(resdir: str, prm: DataParams) -> dict:
    """Reads the results of main.py and builds one entry per caregiver and day."""
    routes = pd.read_csv(os.path.join(resdir, "routes.csv"))
    plan = pd.read_csv(os.path.join(resdir, "shift_plan.csv"), index_col=0)
    nodes = pd.read_csv(os.path.join(resdir, "nodes.csv"))

    # travel times between the locations (same matrices as the model)
    car, walk = travel_matrices(nodes, prm)
    drive = drive_matrix(nodes, prm)
    node_of = {int(p): int(n) for p, n in zip(nodes["patient"], nodes["node"])}
    area_of = {int(p): a for p, a in zip(nodes["patient"], nodes["area"])}
    coord_of = {int(p): (round(float(la), 6), round(float(lo), 6))       # synthetic address (A11, I2)
                for p, la, lo in zip(nodes["patient"], nodes["lat"], nodes["lon"])}

    # partners of double visits: the other caregiver(s) with the same day and job
    partners = (routes.groupby(["day", "job"])["caregiver"].apply(lambda s: sorted(int(c) for c in s))
                .to_dict())

    caregivers = []
    for k in range(1, len(plan.index) + 1):
        week = {}
        for d in DAYS:
            shift = str(plan.loc[f"Caregiver {k}", d]) if f"Caregiver {k}" in plan.index else "off"
            r = routes[(routes["day"] == d) & (routes["caregiver"] == k)].sort_values("pos")
            if shift not in SHIFTS:
                week[d] = {"shift": "off"}
                continue
            e, l = (480 + SHIFTS[shift][0], 480 + SHIFTS[shift][1])
            mode = r["mode"].iat[0] if len(r) else "walk"
            ride = int(r["ride_with"].iat[0]) if len(r) and "ride_with" in r and pd.notna(r["ride_with"].iat[0]) else None

            items, pos, t = [], 0, e          # pos = current node (0 = depot), t = current time
            for i, v in enumerate(r.itertuples(index=False)):
                loc = node_of[int(v.patient)]
                if ride is not None and i == 0:
                    tt, how = int(drive[pos][loc]) + DROP_TIME, f"lift from caregiver {ride}"
                elif mode == "car":
                    tt, how = int(car[pos][loc]), "car" if car[pos][loc] < walk[pos][loc] or pos == loc else "on foot"
                else:
                    tt, how = int(walk[pos][loc]), "on foot"
                if tt > 0:
                    items.append({"type": "travel", "s": t, "e": t + tt, "how": how})
                s, end = to_min(v.start), to_min(v.end)
                if s > t + tt:
                    items.append({"type": "wait", "s": t + tt, "e": s})
                a, b = v.window.split("-")
                items.append({
                    "type": "visit", "s": s, "e": end, "patient": int(v.patient),
                    "area": area_of.get(int(v.patient), ""), "slot": v.slot, "q": int(v.q),
                    "window": v.window.replace("-", " to "), "a": to_min(a), "b": to_min(b),
                    "duration": int(v.duration), "late": float(v.tardiness),
                    "with": [c for c in partners.get((d, int(v.job)), []) if c != k],
                    "pos": int(v.pos),
                    "lat": coord_of[int(v.patient)][0], "lon": coord_of[int(v.patient)][1],
                })
                pos, t = loc, end
            if len(r):                         # back to the depot
                if ride is not None:
                    tt, how = int(drive[pos][0]) + DROP_TIME, f"lift from caregiver {ride}"
                else:
                    tt, how = int((car if mode == "car" else walk)[pos][0]), "car" if mode == "car" else "on foot"
                items.append({"type": "travel", "s": t, "e": t + tt, "how": how, "home": True})
            week[d] = {"shift": shift, "e": e, "l": l, "mode": mode, "ride": ride, "items": items}
        caregivers.append({"id": k, "week": week})
    return {"days": list(DAYS), "caregivers": caregivers}


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Weekly Agenda</title>
<style>
  :root { --txt:#333A40; --muted:#6B747B; --line:#E3EAEE; --blue:#009CDF; --dblue:#006B9A;
          --lblue:#EAF6FC; --red:#D94F36; --lred:#FDEDE9; --green:#3A8F6B; --lgreen:#E7F4EE;
          --shift:#F4F8FA; --bg:#FFFFFF; --h:56px; }
  * { box-sizing:border-box; }
  body { margin:0; font:14px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; color:var(--txt); background:var(--bg); }
  header { position:sticky; top:0; z-index:5; background:var(--bg); border-bottom:1px solid var(--line);
           padding:12px 16px; display:flex; flex-wrap:wrap; gap:12px; align-items:center; }
  h1 { font-size:18px; margin:0 12px 0 0; }
  select, button { font:inherit; padding:6px 10px; border:1px solid #C9D3DA; border-radius:8px; background:#fff; color:var(--txt); }
  button { cursor:pointer; }
  .summary { display:flex; flex-wrap:wrap; gap:8px; padding:12px 16px 0; }
  .card { background:var(--lblue); border-radius:10px; padding:8px 12px; min-width:110px; }
  .card b { display:block; font-size:18px; color:var(--dblue); }
  .card span { font-size:12px; color:var(--muted); }
  .legend { display:flex; flex-wrap:wrap; gap:14px; padding:10px 16px; font-size:12px; color:var(--muted); }
  .legend i { display:inline-block; width:12px; height:12px; border-radius:3px; margin-right:5px; vertical-align:-2px; }
  /* week grid */
  .week { display:grid; grid-template-columns:56px repeat(7, minmax(110px, 1fr)); margin:0 16px 24px; border-top:1px solid var(--line); }
  .dayhead { position:sticky; top:62px; z-index:3; background:var(--bg); text-align:center; padding:8px 4px; border-bottom:1px solid var(--line); }
  .dayhead b { display:block; font-size:15px; }
  .dayhead span { font-size:12px; color:var(--muted); }
  .dayhead.off b, .dayhead.off span { color:#A9B3BA; }
  .hours { position:relative; }
  .hour { height:var(--h); font-size:11px; color:var(--muted); text-align:right; padding-right:6px; transform:translateY(-7px); }
  .col { position:relative; border-left:1px solid var(--line); background:
         repeating-linear-gradient(to bottom, transparent 0, transparent calc(var(--h) - 1px), var(--line) calc(var(--h) - 1px), var(--line) var(--h)); }
  .col.off { background-color:#FAFBFC; }
  .band { position:absolute; left:0; right:0; background:var(--shift); }
  .ev { position:absolute; left:4px; right:4px; border-radius:6px; overflow:hidden; cursor:pointer; padding:2px 6px; font-size:12px; line-height:1.25; }
  .ev.visit { background:var(--blue); color:#fff; border-left:4px solid var(--dblue); z-index:2; }
  .ev.visit.walk { background:#F08A4B; border-left-color:#C8622A; }
  .ev.visit.double { box-shadow: inset 0 0 0 2px var(--red); }
  .ev .badge { position:absolute; right:3px; top:2px; background:var(--red); color:#fff; border-radius:8px; padding:0 5px; font-size:10px; font-weight:600; }
  .ev.travel { left:22px; right:22px; background:repeating-linear-gradient(45deg,#D5DDE2 0 4px,#E9EEF1 4px 8px); color:var(--muted); font-size:10px; padding:0 4px; cursor:default; }
  .ev.wait { left:36px; right:36px; border-left:1px dashed #C9D3DA; background:transparent; cursor:default; border-radius:0; }
  .ev small { opacity:.9; }
  .offlabel { position:absolute; top:40%; width:100%; text-align:center; color:#A9B3BA; font-size:13px; }
  /* list view (phone) */
  .list { display:none; padding:0 16px 24px; }
  .lday { border-top:1px solid var(--line); padding:10px 0; }
  .lday h3 { margin:0 0 6px; font-size:15px; }
  .lday h3 span { font-weight:400; color:var(--muted); font-size:12px; }
  .litem { display:flex; gap:10px; padding:6px 0; }
  .litem .t { width:92px; flex:none; font-variant-numeric:tabular-nums; color:var(--muted); }
  .litem.travel { color:var(--muted); font-size:12px; padding:2px 0 2px 102px; }
  .tag { display:inline-block; font-size:11px; padding:1px 6px; border-radius:10px; margin-left:4px; }
  .tag.double { background:var(--lred); color:var(--red); }
  .tag.late { background:var(--red); color:#fff; }
  /* details */
  #det { position:fixed; right:16px; bottom:16px; width:300px; max-width:calc(100% - 32px); background:#fff; border:1px solid #C9D3DA;
         border-radius:12px; box-shadow:0 8px 24px rgba(0,0,0,.15); padding:14px 16px; display:none; z-index:10; }
  #det h2 { margin:0 0 8px; font-size:16px; color:var(--dblue); }
  #det table { border-collapse:collapse; width:100%; font-size:13px; }
  #det td { padding:3px 0; vertical-align:top; } #det td:first-child { color:var(--muted); width:42%; }
  #det .links { display:flex; gap:8px; margin-top:10px; }
  #det .links a { flex:1; text-align:center; padding:7px 8px; border-radius:8px; background:var(--dblue); color:#fff; text-decoration:none; font-size:13px; }
  #det .links a + a { background:var(--blue); }
  #det .x { position:absolute; right:10px; top:6px; border:0; font-size:18px; background:none; }
  @media (max-width: 760px) { .week { display:none; } .list { display:block; } .dayhead { top:0; } }
  @media print { header button, #det { display:none; } header { position:static; } .dayhead { position:static; }
                 .week { grid-template-columns:44px repeat(7,1fr); } .ev { font-size:10px; } }
</style></head><body>
<header>
  <h1>Weekly agenda</h1>
  <label>Caregiver <select id="cg"></select></label>
  <button onclick="window.print()">Print</button>
</header>
<div class="summary" id="sum"></div>
<div class="legend">
  <span><i style="background:var(--blue)"></i>visit, by car</span>
  <span><i style="background:#F08A4B"></i>visit, on foot</span>
  <span><i style="box-shadow:inset 0 0 0 2px var(--red);background:#fff"></i>double visit (two caregivers)</span>
  <span><i style="background:repeating-linear-gradient(45deg,#D5DDE2 0 3px,#E9EEF1 3px 6px)"></i>travel</span>
  <span><i style="background:var(--shift);border:1px solid var(--line)"></i>shift</span>
  <span><i style="background:var(--red)"></i>late (minutes after the window)</span>
</div>
<div class="week" id="week"></div>
<div class="list" id="list"></div>
<div id="det"><button class="x" onclick="hideDet()">&times;</button><div id="detbody"></div></div>
<script>
const DATA = __DATA__;
const T0 = 480, T1 = 1200, H = 56, PX = H / 60;          // 08:00 to 20:00, pixels per minute
const DAYNAME = {Mon:"Monday",Tue:"Tuesday",Wed:"Wednesday",Thu:"Thursday",Fri:"Friday",Sat:"Saturday",Sun:"Sunday"};
const SHIFTNAME = {M:"Morning 08:00–16:00", A:"Afternoon 12:00–20:00", off:"Day off"};
const hm = m => String(Math.floor(m/60)).padStart(2,"0") + ":" + String(Math.round(m%60)).padStart(2,"0");
const sel = document.getElementById("cg");

DATA.caregivers.forEach(c => sel.add(new Option("Caregiver " + c.id, c.id)));
try { const saved = localStorage.getItem("agenda_cg"); if (saved) sel.value = saved; } catch (e) {}
sel.onchange = () => { try { localStorage.setItem("agenda_cg", sel.value); } catch (e) {} render(); };

function render() {
  const c = DATA.caregivers.find(x => String(x.id) === sel.value);
  renderSummary(c); renderWeek(c); renderList(c); hideDet();
}

function renderSummary(c) {
  let shifts = 0, visits = 0, travel = 0, car = 0, work = 0;
  for (const d of DATA.days) {
    const w = c.week[d]; if (w.shift === "off") continue;
    shifts++; if (w.mode === "car") car++;
    for (const it of w.items) {
      if (it.type === "visit") { visits++; work += it.e - it.s; }
      if (it.type === "travel") travel += it.e - it.s;
    }
  }
  document.getElementById("sum").innerHTML =
    card(shifts, "shifts this week") + card(visits, "visits") + card((work/60).toFixed(1) + " h", "with patients") +
    card((travel/60).toFixed(1) + " h", "travelling") + card(car, "days with a car");
}
const card = (v, t) => `<div class="card"><b>${v}</b><span>${t}</span></div>`;

function renderWeek(c) {
  let h = '<div></div>';
  for (const d of DATA.days) {
    const w = c.week[d];
    const how = w.shift === "off" ? "" : (w.mode === "car" ? " · car" : (w.ride ? " · lift from " + w.ride : " · on foot"));
    h += `<div class="dayhead ${w.shift === "off" ? "off" : ""}"><b>${DAYNAME[d]}</b><span>${SHIFTNAME[w.shift]}${how}</span></div>`;
  }
  h += '<div class="hours">';
  for (let t = T0; t < T1; t += 60) h += `<div class="hour">${hm(t)}</div>`;
  h += '</div>';
  for (const d of DATA.days) {
    const w = c.week[d];
    h += `<div class="col ${w.shift === "off" ? "off" : ""}" style="height:${(T1-T0)*PX}px">`;
    if (w.shift === "off") { h += '<div class="offlabel">day off</div></div>'; continue; }
    h += `<div class="band" style="top:${(w.e-T0)*PX}px;height:${(w.l-w.e)*PX}px"></div>`;
    w.items.forEach((it, i) => {
      const top = (Math.max(it.s, T0) - T0) * PX, ht = Math.max(it.type === "visit" ? 16 : 3, (Math.min(it.e, T1) - Math.max(it.s, T0)) * PX - 1);
      if (it.type === "travel") {
        h += `<div class="ev travel" style="top:${top}px;height:${ht}px" title="${it.how}, ${it.e-it.s} min">${ht > 11 ? it.how + " " + (it.e-it.s) + "′" : ""}</div>`;
      } else if (it.type === "wait") {
        if (it.e - it.s >= 15) h += `<div class="ev wait" style="top:${top}px;height:${ht}px" title="waiting ${it.e-it.s} min"></div>`;
      } else {
        const cls = ["ev","visit", w.mode === "car" ? "" : "walk", it.q > 1 ? "double" : "", it.late > 0 ? "late" : ""].join(" ");
        const line2 = ht > 28 ? `<br><small>${it.area}${it.q > 1 ? " · with " + it.with.join(", ") : ""}</small>` : "";
        h += `<div class="${cls}" style="top:${top}px;height:${ht}px" onclick="showDet('${d}',${i})">` +
             `<b>${hm(it.s)}</b> Patient ${it.patient}${line2}${it.late > 0 ? `<span class="badge">${Math.round(it.late)}′ late</span>` : ""}</div>`;
      }
    });
    h += '</div>';
  }
  document.getElementById("week").innerHTML = h;
}

function renderList(c) {
  let h = "";
  for (const d of DATA.days) {
    const w = c.week[d];
    if (w.shift === "off") { h += `<div class="lday"><h3>${DAYNAME[d]} <span>day off</span></h3></div>`; continue; }
    const how = w.mode === "car" ? "car" : (w.ride ? "lift from caregiver " + w.ride : "on foot");
    h += `<div class="lday"><h3>${DAYNAME[d]} <span>${SHIFTNAME[w.shift]} · ${how}</span></h3>`;
    w.items.forEach((it, i) => {
      if (it.type === "travel") h += `<div class="litem travel">${it.how}, ${it.e-it.s} min${it.home ? " (back to APOIO)" : ""}</div>`;
      if (it.type === "visit") h += `<div class="litem" onclick="showDet('${d}',${i})"><div class="t">${hm(it.s)}–${hm(it.e)}</div>` +
        `<div><b>Patient ${it.patient}</b> · ${it.area} <a href="https://www.google.com/maps/search/?api=1&query=${it.lat},${it.lon}" target="_blank" rel="noopener" onclick="event.stopPropagation()" style="color:var(--blue);font-size:12px">map</a>${it.q > 1 ? `<span class="tag double">with ${it.with.join(", ")}</span>` : ""}` +
        `${it.late > 0 ? `<span class="tag late">${Math.round(it.late)} min late</span>` : ""}</div></div>`;
    });
    h += "</div>";
  }
  document.getElementById("list").innerHTML = h;
}

function showDet(d, i) {
  const c = DATA.caregivers.find(x => String(x.id) === sel.value), it = c.week[d].items[i];
  const rows = [
    ["Day", DAYNAME[d]], ["Time", hm(it.s) + " to " + hm(it.e) + " (" + it.duration + " min)"],
    ["Agreed window", it.window], ["Area", it.area], ["Period", it.slot],
    ["Caregivers", it.q > 1 ? "two, together with caregiver " + it.with.join(", ") : "one"],
    ["Visit of the day", "no. " + it.pos],
    ["Address", `${it.lat.toFixed(5)}, ${it.lon.toFixed(5)}<br><small style="color:var(--muted)">synthetic location</small>`],
  ];
  if (it.late > 0) rows.push(["Late", Math.round(it.late) + " min after the window"]);
  const maps = `https://www.google.com/maps/search/?api=1&query=${it.lat},${it.lon}`;
  const nav = `https://www.google.com/maps/dir/?api=1&destination=${it.lat},${it.lon}&travelmode=${c.week[d].mode === "car" ? "driving" : "walking"}`;
  document.getElementById("detbody").innerHTML = `<h2>Patient ${it.patient}</h2><table>` +
    rows.map(r => `<tr><td>${r[0]}</td><td>${r[1]}</td></tr>`).join("") + "</table>" +
    `<div class="links"><a href="${maps}" target="_blank" rel="noopener">Show on map</a>` +
    `<a href="${nav}" target="_blank" rel="noopener">Directions</a></div>`;
  document.getElementById("det").style.display = "block";
}
function hideDet() { document.getElementById("det").style.display = "none"; }
document.addEventListener("keydown", e => { if (e.key === "Escape") hideDet(); });
render();
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser(description="Weekly calendar per caregiver")
    ap.add_argument("--dir", default=os.path.join(HERE, "results"))
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    data = load(a.dir, DataParams())
    out = os.path.join(a.dir, "calendar.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False, default=float)))
    print(f"written: {out}")
    if not a.no_open:
        webbrowser.open("file://" + os.path.abspath(out))


if __name__ == "__main__":
    main()
