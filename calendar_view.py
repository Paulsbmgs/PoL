"""Weekly calendar per caregiver as a standalone HTML file (only pandas and numpy required).

Usage (after python main.py):
    python calendar_view.py                  # writes results/calendar.html and opens it
    python calendar_view.py --dir results --no-open

Content: a week grid with one column per weekday and one row per hour (08:00 to 20:00). A drop-down
selects the caregiver; the page then shows the shifts, the visits (patient, area, time, double visit
with whom), the travel between visits (car or on foot, lift from a colleague) and a short weekly
summary. Clicking a visit opens its details. On a phone the week is shown as a list per day.
Layout: minimal and print-friendly (A4 landscape), greys with Técnico blue only as highlight,
one font size, square boxes and 1px lines.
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
  /* minimal, print-friendly layout: greys, black text, one font size, square boxes, 1px lines;
     Técnico blue only as highlight (visit marker, late visits, toolbar line) */
  :root { --blue:#009DE0;      /* Técnico blue, highlights only */
          --frame:#404040;     /* visit frames */
          --dark:#808080;      /* outer frames, header lines */
          --line:#D0D0D0;      /* grid and table lines */
          --travel:#E3E3E3;    /* travel */
          --head:#EFEFEF;      /* table and day headers */
          --shade:#F7F7F7;     /* shift band, toolbar */
          --muted:#5F5F5F;     /* secondary text */
          --h:72px; }
  * { box-sizing:border-box; border-radius:0; }
  body { margin:0; font:12px/1.35 Arial, Helvetica, sans-serif; color:#000; background:#fff;
         -webkit-print-color-adjust:exact; print-color-adjust:exact; }
  b, th { font-weight:bold; }
  .toolbar { position:sticky; top:0; z-index:5; display:flex; flex-wrap:wrap; gap:12px; align-items:center;
             padding:6px 12px; background:var(--shade); border-bottom:2px solid var(--blue); }
  h1 { font-size:14px; margin:0 12px 0 0; }
  select, button { font:inherit; padding:2px 8px; border:1px solid var(--dark); background:#fff; color:#000; }
  button { background:var(--head); cursor:pointer; }
  section { margin:12px; }
  h2 { font-size:12px; margin:0 0 4px; padding-bottom:2px; border-bottom:1px solid var(--dark); }
  table { border-collapse:collapse; }
  th, td { border:1px solid var(--line); padding:2px 6px; text-align:left; vertical-align:top; }
  th { background:var(--head); }
  td.num { text-align:right; font-variant-numeric:tabular-nums; }
  .legend { display:flex; flex-wrap:wrap; gap:16px; color:var(--muted); }
  .legend i { display:inline-block; width:12px; height:10px; margin-right:4px; vertical-align:-1px; border:1px solid var(--dark); }
  /* week grid */
  .week { display:grid; grid-template-columns:48px repeat(7, minmax(100px, 1fr)); border:1px solid var(--dark); }
  .dayhead { background:var(--head); padding:3px 4px; border-left:1px solid var(--line); border-bottom:1px solid var(--dark); }
  .dayhead span { display:block; color:var(--muted); }
  .corner { background:var(--head); border-bottom:1px solid var(--dark); }
  .hour { height:var(--h); padding:0 4px; text-align:right; color:var(--muted); border-top:1px solid var(--line); }
  .hour:first-child { border-top:0; }
  .col { position:relative; height:calc(12 * var(--h)); border-left:1px solid var(--line);
         background:repeating-linear-gradient(to bottom, transparent 0, transparent calc(var(--h) - 1px), var(--line) calc(var(--h) - 1px), var(--line) var(--h)); }
  .band { position:absolute; left:0; right:0; background:var(--shade); }
  .ev { position:absolute; left:3px; right:3px; overflow:hidden; padding:0 3px; }
  .ev.visit { z-index:2; min-height:14px; background:#fff; border:1px solid var(--frame); border-left:3px solid var(--blue); cursor:pointer; }
  .ev.visit.double { border-width:2px 2px 2px 3px; }
  .ev.travel { left:16px; right:16px; background:var(--travel); color:var(--muted); white-space:nowrap; }
  .ev.wait { left:28px; right:auto; width:0; border-left:1px dotted var(--dark); }
  .late { font-weight:bold; color:var(--blue); }
  .offlabel { position:absolute; top:45%; width:100%; text-align:center; color:var(--muted); }
  /* list view (phone) */
  .list { display:none; }
  .list table { width:100%; margin-bottom:8px; }
  .list td.t { width:90px; white-space:nowrap; font-variant-numeric:tabular-nums; }
  .list tr.travel td, .list td.tr, .list tr.sub td { color:var(--muted); }
  .list td.tr { white-space:nowrap; }
  /* details */
  #det { position:fixed; right:12px; bottom:12px; width:320px; max-width:calc(100% - 24px); z-index:10; display:none;
         background:#fff; border:1px solid var(--dark); }
  #det .dhead { display:flex; justify-content:space-between; align-items:center; padding:3px 6px; background:var(--head); border-bottom:1px solid var(--dark); }
  #det .dhead button { padding:0 6px; }
  #det table { width:100%; }
  #det th, #det td { border-left:0; border-right:0; }
  #det th { width:40%; background:#fff; }
  #det .links { display:flex; gap:6px; padding:6px; }
  #det .links a { flex:1; text-align:center; padding:2px 6px; border:1px solid var(--dark); background:var(--head); color:#000; text-decoration:none; }
  @media (max-width: 760px) { .week { display:none; } .list { display:block; } }
  @media print {
    @page { size:A4 landscape; margin:10mm; }
    :root { --h:11mm; }
    body { font-size:9pt; }
    .toolbar { position:static; background:#fff; padding:0 0 4px; margin-bottom:6px; }
    .toolbar label, .toolbar button, #det { display:none; }
    section { margin:0 0 6px; }
    .week { display:grid !important; break-inside:avoid; }
    /* page 2: all visits as tables, three columns (short visits overlap in the time grid) */
    .list { display:block !important; columns:3; column-gap:6mm; break-before:page; }
    .list h2 { column-span:all; }
    .list table { break-inside:avoid; margin-bottom:3mm; }
    .list th, .list td { padding:0 4px; line-height:1.2; }
  }
</style></head><body>
<div class="toolbar">
  <h1 id="title">Weekly agenda</h1>
  <label>Caregiver <select id="cg"></select></label>
  <button onclick="window.print()">Print</button>
</div>
<section><h2>Summary</h2><table id="sum"></table></section>
<section class="legend">
  <span><i style="background:#fff;border:1px solid var(--frame);border-left:3px solid var(--blue)"></i>visit</span>
  <span><i style="background:#fff;border:2px solid var(--frame);border-left:3px solid var(--blue)"></i>double visit (2×, two caregivers)</span>
  <span><i style="background:var(--travel)"></i>travel</span>
  <span><i style="background:var(--shade)"></i>shift</span>
  <span><span class="late">+n min late</span> = minutes after the agreed window</span>
</section>
<section><div class="week" id="week"></div><div class="list" id="list"></div></section>
<div id="det"><div class="dhead"><b id="dettitle"></b><button onclick="hideDet()">Close</button></div><div id="detbody"></div></div>
<script>
const DATA = __DATA__;
const T0 = 480, T1 = 1200, SPAN = T1 - T0;                 // 08:00 to 20:00 in minutes
const pct = m => (100 * m / SPAN).toFixed(3) + "%";         // positions in % so that print can change the height
const DAYNAME = {Mon:"Monday",Tue:"Tuesday",Wed:"Wednesday",Thu:"Thursday",Fri:"Friday",Sat:"Saturday",Sun:"Sunday"};
const SHIFTNAME = {M:"Morning 08:00–16:00", A:"Afternoon 12:00–20:00", off:"Day off"};
const hm = m => String(Math.floor(m/60)).padStart(2,"0") + ":" + String(Math.round(m%60)).padStart(2,"0");
const lateTxt = it => it.late > 0 ? ` <span class="late">+${Math.round(it.late)} min late</span>` : "";
const sel = document.getElementById("cg");

DATA.caregivers.forEach(c => sel.add(new Option("Caregiver " + c.id, c.id)));
try { const saved = localStorage.getItem("agenda_cg"); if (saved) sel.value = saved; } catch (e) {}
sel.onchange = () => { try { localStorage.setItem("agenda_cg", sel.value); } catch (e) {} render(); };

function render() {
  const c = DATA.caregivers.find(x => String(x.id) === sel.value);
  document.getElementById("title").textContent = "Weekly agenda – Caregiver " + c.id;
  document.title = "Weekly agenda – Caregiver " + c.id;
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
  const cols = [["Shifts", shifts], ["Visits", visits], ["With patients", (work/60).toFixed(1) + " h"],
                ["Travelling", (travel/60).toFixed(1) + " h"], ["Days with a car", car]];
  document.getElementById("sum").innerHTML =
    "<tr>" + cols.map(x => `<th>${x[0]}</th>`).join("") + "</tr><tr>" + cols.map(x => `<td class="num">${x[1]}</td>`).join("") + "</tr>";
}

function howTxt(w) { return w.mode === "car" ? "car" : (w.ride ? "lift from caregiver " + w.ride : "on foot"); }

function renderWeek(c) {
  let h = '<div class="corner"></div>';
  for (const d of DATA.days) {
    const w = c.week[d];
    h += `<div class="dayhead"><b>${DAYNAME[d]}</b><span>${SHIFTNAME[w.shift]}${w.shift === "off" ? "" : " · " + howTxt(w)}</span></div>`;
  }
  h += "<div>";
  for (let t = T0; t < T1; t += 60) h += `<div class="hour">${hm(t)}</div>`;
  h += "</div>";
  for (const d of DATA.days) {
    const w = c.week[d];
    h += '<div class="col">';
    if (w.shift === "off") { h += '<div class="offlabel">day off</div></div>'; continue; }
    h += `<div class="band" style="top:${pct(w.e - T0)};height:${pct(w.l - w.e)}"></div>`;
    w.items.forEach((it, i) => {
      const s = Math.max(it.s, T0), e = Math.min(it.e, T1), pos = `top:${pct(s - T0)};height:${pct(e - s)}`;
      if (it.type === "travel") {
        h += `<div class="ev travel" style="${pos}" title="${it.how}, ${it.e - it.s} min">${it.e - it.s >= 12 ? it.how + ", " + (it.e - it.s) + " min" : ""}</div>`;
      } else if (it.type === "wait") {
        if (it.e - it.s >= 15) h += `<div class="ev wait" style="${pos}" title="waiting ${it.e - it.s} min"></div>`;
      } else {
        const extra = it.e - it.s >= 30 ? `<br>${it.area}${it.q > 1 ? " · with " + it.with.join(", ") : ""}` : "";
        h += `<div class="ev visit${it.q > 1 ? " double" : ""}" style="${pos}" onclick="showDet('${d}',${i})">` +
             `<b>${hm(it.s)}</b> Patient ${it.patient}${it.q > 1 ? " (2×)" : ""}${lateTxt(it)}${extra}</div>`;
      }
    });
    h += "</div>";
  }
  document.getElementById("week").innerHTML = h;
}

function renderList(c) {
  let h = `<h2>Visits per day – Caregiver ${c.id}</h2>`;
  for (const d of DATA.days) {
    const w = c.week[d];
    h += `<table><tr><th colspan="3">${DAYNAME[d]} · ${SHIFTNAME[w.shift]}${w.shift === "off" ? "" : " · " + howTxt(w)}</th></tr>`;
    if (w.shift !== "off") {
      h += '<tr class="sub"><td>Time</td><td>Visit</td><td>Travel before</td></tr>';
      let travel = "";                                   // travel leg leading to the next visit
      w.items.forEach((it, i) => {
        if (it.type === "travel" && it.home) h += `<tr class="travel"><td></td><td>back to APOIO</td><td>${it.how}, ${it.e - it.s} min</td></tr>`;
        else if (it.type === "travel") travel = `${it.how}, ${it.e - it.s} min`;
        if (it.type === "visit") {
          h += `<tr onclick="showDet('${d}',${i})"><td class="t">${hm(it.s)}–${hm(it.e)}</td>` +
               `<td><b>Patient ${it.patient}</b> · ${it.area}${it.q > 1 ? " · with " + it.with.join(", ") : ""}${lateTxt(it)}</td>` +
               `<td class="tr">${travel}</td></tr>`;
          travel = "";
        }
      });
    }
    h += "</table>";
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
    ["Address", `${it.lat.toFixed(5)}, ${it.lon.toFixed(5)} (synthetic location)`],
  ];
  if (it.late > 0) rows.push(["Late", Math.round(it.late) + " min after the window"]);
  const maps = `https://www.google.com/maps/search/?api=1&query=${it.lat},${it.lon}`;
  const nav = `https://www.google.com/maps/dir/?api=1&destination=${it.lat},${it.lon}&travelmode=${c.week[d].mode === "car" ? "driving" : "walking"}`;
  document.getElementById("dettitle").textContent = "Patient " + it.patient;
  document.getElementById("detbody").innerHTML = "<table>" + rows.map(r => `<tr><th>${r[0]}</th><td>${r[1]}</td></tr>`).join("") + "</table>" +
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
