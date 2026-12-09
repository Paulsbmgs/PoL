"""Monthly calendar for June per caregiver as a standalone HTML file, in the style of calendar_view.py.

Usage (after python main_june.py):
    python calendar_view_june.py             # writes results/june/calendar_june.html and opens it

Content: at the top a table of the disruptions taken into account (events_june.csv), below a month grid
(Monday to Sunday, one cell per day). A drop-down selects the caregiver; each day shows the shift, the
mode of transport and the visits; medical appointments are highlighted. Layout as calendar_view.py: greys with Técnico blue only as highlight.
Print: exactly two pages A4 landscape (page 1: disruptions and weeks 1-2, page 2: weeks 3-5); each page
is scaled down before printing if its content would not fit.
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import webbrowser

import pandas as pd

from config import DAYS
from config_june import JuneParams
from main import HERE

RESDIR = os.path.join(HERE, "results")
JUNEDIR = os.path.join(RESDIR, "june")
EVENT_NAMES = {"absence": "Caregiver absent", "appointment": "Medical appointment",
               "cancel": "Patient cancels all visits", "condition": "Patient needs two caregivers from now on",
               "breakdown": "One vehicle in the garage"}


def load() -> dict:
    jp = JuneParams()
    routes = pd.read_csv(os.path.join(JUNEDIR, "june_routes.csv"))
    plan = pd.read_csv(os.path.join(JUNEDIR, "june_shift_plan.csv"), index_col=0)
    nodes = pd.read_csv(os.path.join(RESDIR, "nodes.csv"))
    events = pd.read_csv(os.path.join(HERE, "events_june.csv"), comment="#", dtype=str).fillna("")
    area_of = {int(p): a for p, a in zip(nodes["patient"], nodes["area"])}
    partners = routes.groupby(["date", "job"])["caregiver"].apply(lambda s: sorted(int(c) for c in s)).to_dict()

    ev = []
    for r in events.itertuples(index=False):
        day = dt.date.fromisoformat(r.date)
        who = (f"Caregiver {r.target}" if r.type == "absence" else
               f"Patient {r.target}" if r.target else "–")
        ev.append({"date": f"{day.day} {calendar.month_abbr[day.month]}", "day": DAYS[day.weekday()],
                   "event": EVENT_NAMES[r.type], "who": who, "time": r.time})

    dates = [dt.date(jp.year, jp.month, i) for i in range(1, calendar.monthrange(jp.year, jp.month)[1] + 1)]
    caregivers = []
    for k, row in enumerate(plan.itertuples(index=False), start=1):
        month = []
        for day, shift in zip(dates, row):
            r = routes[(routes["date"] == str(day)) & (routes["caregiver"] == k)].sort_values("pos")
            ride = r["ride_with"].iat[0] if len(r) else None
            month.append({
                "date": day.day, "dow": day.weekday(), "shift": shift,
                "mode": r["mode"].iat[0] if len(r) else "", "ride": int(ride) if pd.notna(ride) else None,
                "visits": [{"s": v.start, "e": v.end, "patient": int(v.patient), "area": area_of.get(int(v.patient), ""),
                            "appt": v.slot == "appointment", "late": float(v.tardiness),
                            "with": [c for c in partners.get((str(day), int(v.job)), []) if c != k]}
                           for v in r.itertuples(index=False)],
            })
        caregivers.append({"id": k, "month": month})
    return {"title": f"{calendar.month_name[jp.month]} {jp.year}", "events": ev, "caregivers": caregivers}


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Monthly Agenda</title>
<style>
  /* same look as calendar_view.py: greys, one font size, square boxes, 1px lines, Técnico blue as highlight */
  :root { --blue:#009DE0; --frame:#404040; --dark:#808080; --line:#D0D0D0;
          --head:#EFEFEF; --shade:#F7F7F7; --muted:#5F5F5F; }
  * { box-sizing:border-box; border-radius:0; }
  body { margin:0; font:12px/1.35 Arial, Helvetica, sans-serif; color:#000; background:#fff;
         -webkit-print-color-adjust:exact; print-color-adjust:exact; }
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
  .legend { display:flex; flex-wrap:wrap; gap:16px; color:var(--muted); }
  .legend i { display:inline-block; width:12px; height:10px; margin-right:4px; vertical-align:-1px; border:1px solid var(--dark); }
  /* month grid */
  .month { display:grid; grid-template-columns:repeat(7, minmax(120px, 1fr)); border:1px solid var(--dark); }
  .dayhead { background:var(--head); padding:3px 4px; border-left:1px solid var(--line); border-bottom:1px solid var(--dark); font-weight:bold; }
  .cell { min-height:90px; padding:3px 4px; border-left:1px solid var(--line); border-top:1px solid var(--line); }
  .cell.off { background:var(--shade); }
  .cell.absent { background:repeating-linear-gradient(45deg, var(--shade) 0, var(--shade) 6px, #fff 6px, #fff 12px); }
  .cell.empty { background:#fff; }
  .date { font-weight:bold; }
  .info { color:var(--muted); margin-bottom:2px; }
  .v { padding:0 3px; margin-bottom:1px; border-left:3px solid var(--line); }
  .v.appt { border:1px solid var(--frame); border-left:3px solid var(--blue); font-weight:bold; }
  .late { font-weight:bold; color:var(--blue); }
  .ptitle, .rep { display:none; }
  #m1sec { margin-bottom:0; }
  #m2sec { margin-top:0; }
  #m2 { border-top:0; }
  /* print: two fixed A4 landscape pages (277 x 190 mm inside the margins), set by fit() before printing */
  @media print {
    @page { size:A4 landscape; margin:10mm; }
    .toolbar { display:none; }
  }
  body.printing { font-size:8pt; }
  body.printing .page { width:277mm; height:189mm; overflow:hidden; }
  body.printing #p1 { break-after:page; }
  body.printing .inner { transform-origin:top left; }
  body.printing section, body.printing #m1sec, body.printing #m2sec { margin:0 0 2mm; }
  body.printing .ptitle { display:block; font-size:10pt; margin:0 0 2mm; }
  body.printing .rep { display:block; }
  body.printing #m2 { border-top:1px solid var(--dark); }
  body.printing .cell { min-height:0; padding:1px 3px; }
  body.printing .v { margin-bottom:0; line-height:1.2; }
</style></head><body>
<div class="toolbar">
  <h1 id="title">Monthly agenda</h1>
  <label>Caregiver <select id="cg"></select></label>
  <button onclick="window.print()">Print</button>
</div>
<div class="page" id="p1"><div class="inner">
<h1 class="ptitle" id="ptitle"></h1>
<section><h2>Disruptions taken into account</h2><table id="events"></table></section>
<section class="legend">
  <span><i style="border-left:3px solid var(--line)"></i>visit</span>
  <span><i style="border:1px solid var(--frame);border-left:3px solid var(--blue)"></i>medical appointment (2 h, by car)</span>
  <span><i style="background:var(--shade)"></i>day off</span>
  <span><i style="background:repeating-linear-gradient(45deg, var(--shade) 0, var(--shade) 3px, #fff 3px, #fff 6px)"></i>absent</span>
</section>
<section id="m1sec"><div class="month" id="m1"></div></section>
</div></div>
<div class="page" id="p2"><div class="inner"><section id="m2sec"><div class="month" id="m2"></div></section></div></div>
<script>
const DATA = __DATA__;
const DOW = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"];
const SHIFTNAME = {M:"Morning 08:00–16:00", A:"Afternoon 12:00–20:00", off:"Day off", absent:"Absent"};
const sel = document.getElementById("cg");

document.getElementById("events").innerHTML = DATA.events.length
  ? "<tr><th>Date</th><th>Day</th><th>Event</th><th>Who</th><th>Time</th></tr>" +
    DATA.events.map(e => `<tr><td>${e.date}</td><td>${e.day}</td><td>${e.event}</td><td>${e.who}</td><td>${e.time}</td></tr>`).join("")
  : "<tr><td>no disruptions</td></tr>";

DATA.caregivers.forEach(c => sel.add(new Option("Caregiver " + c.id, c.id)));
try { const saved = localStorage.getItem("agenda_cg"); if (saved) sel.value = saved; } catch (e) {}
sel.onchange = () => { try { localStorage.setItem("agenda_cg", sel.value); } catch (e) {} render(); };

function howTxt(d) { return d.ride ? "lift from caregiver " + d.ride : (d.mode === "car" ? "car" : "on foot"); }

function render() {
  const c = DATA.caregivers.find(x => String(x.id) === sel.value);
  document.title = document.getElementById("title").textContent = document.getElementById("ptitle").textContent =
    `Monthly agenda ${DATA.title} – Caregiver ${c.id}`;
  const head = DOW.map(d => `<div class="dayhead">${d}</div>`).join("");
  let h = head + '<div class="cell empty"></div>'.repeat(c.month[0].dow), h2 = head.replaceAll('"dayhead"', '"dayhead rep"');
  for (const d of c.month) {
    if (c.month[0].dow + d.date - 1 === 14) { document.getElementById("m1").innerHTML = h; h = h2; }  // week 3 starts page 2
    const cls = d.shift === "off" ? " off" : d.shift === "absent" ? " absent" : "";
    h += `<div class="cell${cls}"><div class="date">${d.date}</div><div class="info">${SHIFTNAME[d.shift]}` +
         `${d.visits.length ? " · " + howTxt(d) : ""}</div>`;
    for (const v of d.visits) {
      const late = v.late > 0 ? ` <span class="late">+${Math.round(v.late)} min</span>` : "";
      const txt = v.appt ? `${v.s}–${v.e} Patient ${v.patient} to the doctor`
                         : `${v.s} Patient ${v.patient}${v.with.length ? " (2×, with " + v.with.join(", ") + ")" : ""}`;
      h += `<div class="v${v.appt ? " appt" : ""}" title="${v.s}–${v.e} · ${v.area}">${txt}${late}</div>`;
    }
    h += "</div>";
  }
  document.getElementById("m2").innerHTML = h;
}

// before printing: scale each page so that its content fits on one A4 landscape page
function fit() {
  document.body.classList.add("printing");
  for (const page of document.querySelectorAll(".page")) {
    const inner = page.firstElementChild, W = page.clientWidth, H = page.clientHeight;
    let s = 1;
    for (let i = 0; i < 4; i++) {                 // wider content wraps less, so iterate a few times
      inner.style.width = (W / s) + "px";
      s = Math.min(1, H / inner.offsetHeight);
    }
    inner.style.width = (W / s) + "px";
    inner.style.transform = `scale(${s})`;
  }
}
function unfit() {
  document.body.classList.remove("printing");
  for (const inner of document.querySelectorAll(".inner")) inner.style.width = inner.style.transform = "";
}
window.addEventListener("beforeprint", fit);
window.addEventListener("afterprint", unfit);
render();
</script></body></html>"""


def main():
    out = os.path.join(JUNEDIR, "calendar_june.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(TEMPLATE.replace("__DATA__", json.dumps(load(), ensure_ascii=False, default=float)))
    print(f"written: {out}")
    webbrowser.open("file://" + os.path.abspath(out))


if __name__ == "__main__":
    main()
