"""Visualization of the results as a standalone HTML file (only pandas required).

Usage (in the folder "PoL Code Test", after python main.py):
    python data_visualization.py                 # writes results/routes.html and opens it
    python data_visualization.py --dir results --no-open
    also writes results/travel_matrix.html (travel times between all locations)

Content: route plan per day as a Gantt chart (caregiver view and patient view; bar = visit,
thin line = time window), daily KPIs from kpis.json, the weekly shift plan and a map
of the patient locations on OpenStreetMap.
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import os
import subprocess
import time
import webbrowser

import pandas as pd

from config import DAYS, SHIFTS, DataParams
from step0_data import travel_matrices

HERE = os.path.dirname(os.path.abspath(__file__))


def to_min(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
TILE_CACHE = os.path.join(HERE, "map_cache")


def basemap(points: list, z: int = 15, margin: float = 0.004) -> dict | None:
    """OSM tiles for the area of the points; downloaded once, then read from map_cache/ (OSM tile usage policy)."""
    def tile_xy(lat, lon):
        n = 2 ** z
        return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    lats, lons = [p["lat"] for p in points], [p["lon"] for p in points]
    x0, y0 = tile_xy(max(lats) + margin, min(lons) - margin)
    x1, y1 = tile_xy(min(lats) - margin, max(lons) + margin)
    os.makedirs(TILE_CACHE, exist_ok=True)
    tiles = []
    try:
        for tx in range(int(x0), int(x1) + 1):
            for ty in range(int(y0), int(y1) + 1):
                f = os.path.join(TILE_CACHE, f"{z}_{tx}_{ty}.png")
                if not os.path.exists(f):
                    # curl instead of urllib: uses the system certificates (python.org Python on macOS has none)
                    subprocess.run(["curl", "-sSf", "--max-time", "10", "-A", "uni-routing-project/1.0 (course work)",
                                    "-o", f + ".tmp", TILE_URL.format(z=z, x=tx, y=ty)], check=True)
                    os.replace(f + ".tmp", f)
                    time.sleep(0.2)  # go easy on the OSM servers
                with open(f, "rb") as fh:
                    tiles.append({"x": tx, "y": ty, "src": "data:image/png;base64," + base64.b64encode(fh.read()).decode()})
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"map background not available ({e}), drawing the map without background")
        return None
    return {"z": z, "box": [x0, y0, x1, y1], "tiles": tiles}


def load(resdir: str) -> dict:
    tours = pd.read_csv(os.path.join(resdir, "routes.csv"))
    plan = pd.read_csv(os.path.join(resdir, "shift_plan.csv"), index_col=0)
    with open(os.path.join(resdir, "kpis.json"), encoding="utf-8") as f:
        kpis = json.load(f)

    jobs = []
    for r in tours.itertuples(index=False):
        a, b = r.window.split("-")
        jobs.append({
            "day": r.day, "caregiver": int(r.caregiver), "mode": r.mode, "pos": int(r.pos),
            "job": int(r.job), "patient": str(r.patient), "slot": r.slot, "q": int(r.q),
            "a": to_min(a), "b": to_min(b), "s": to_min(r.start), "e": to_min(r.end),
            "window": r.window, "start": r.start, "end": r.end,
            "duration": int(r.duration), "tard": float(r.tardiness),
            "ride": int(r.ride_with) if "ride_with" in tours and pd.notna(r.ride_with) else None,
        })
    nodes = pd.read_csv(os.path.join(resdir, "nodes.csv"))
    areas = {str(p): a for p, a in zip(nodes["patient"], nodes["area"])}
    jobs_per_pat = pd.read_csv(os.path.join(resdir, "jobs.csv"))["patient"].astype(str).value_counts().to_dict()
    points = [{"patient": str(r.patient), "area": r.area, "lat": float(r.lat), "lon": float(r.lon),
               "jobs": int(jobs_per_pat.get(str(r.patient), 0))} for r in nodes.itertuples(index=False)]
    shifts = {name: [480 + s, 480 + e] for name, (s, e) in SHIFTS.items()}
    return {
        "days": list(DAYS),
        "jobs": jobs,
        "plan": {"rows": list(plan.index), "cols": list(plan.columns), "cells": plan.values.tolist()},
        "shifts": shifts,
        "areas": areas,
        "points": points,
        "basemap": basemap(points),
        "kpis": kpis.get("days", {}),
        "week": kpis.get("week", {}),
        "U": kpis.get("understaffing_U"),
    }


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Route and shift plan</title>
<style>
:root{color-scheme:light;--surface:#fff;--surface-2:#f5f5f4;--text:#191919;--text-2:#666;--grid:#e6e6e6;
 --car:#257de0;--walk:#f47230;--shift:#ecebe8;--late:#ec4647;--window:#8a8a8a;
 --c1:#257de0;--c2:#f47230;--c3:#00b894;--c4:#f2a600;--c5:#ee7fac}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--surface:#191919;--surface-2:#222;--text:#efefef;
 --text-2:#9c9c9c;--grid:#333;--car:#338ced;--walk:#e76624;--shift:#2a2a2a;--late:#eb6263;--window:#777;
 --c1:#338ced;--c2:#e76624;--c3:#00a888;--c4:#d28e05;--c5:#e24d8b}}
*{box-sizing:border-box}
body{margin:0;font:14px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--surface);color:var(--text)}
main{max-width:1200px;margin:0 auto;padding:24px}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:32px 0 8px}
.sub{color:var(--text-2);margin:0 0 20px}
.bar{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap}
.tabs{display:flex;gap:4px;margin-bottom:16px;flex-wrap:wrap}
.tabs button{font:inherit;border:1px solid var(--grid);background:var(--surface);color:var(--text);
 padding:6px 14px;border-radius:6px;cursor:pointer}
.tabs button[aria-selected=true]{background:var(--text);color:var(--surface);border-color:var(--text)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;margin-bottom:16px}
.tile{background:var(--surface-2);border-radius:8px;padding:10px 12px}
.tile .v{font-size:20px;font-weight:600;font-variant-numeric:tabular-nums}
.tile .l{color:var(--text-2);font-size:12px}
.legend{display:flex;gap:18px;color:var(--text-2);font-size:12px;margin:0 0 8px;flex-wrap:wrap}
.legend span{display:inline-flex;align-items:center;gap:6px}
.legend [hidden]{display:none}
.sw{width:14px;height:10px;border-radius:3px;display:inline-block}
svg text{fill:var(--text-2);font-size:11px}
svg .row-label{fill:var(--text);font-size:12px}
svg .mlbl{fill:#191919;font-size:12px;font-weight:600;paint-order:stroke;stroke:#fff;stroke-width:4px;stroke-linejoin:round}
svg .lbl{paint-order:stroke;stroke:var(--surface);stroke-width:4px;stroke-linejoin:round}
.job{cursor:pointer}.job:hover{opacity:.8}
#tip{position:fixed;pointer-events:none;background:var(--text);color:var(--surface);padding:8px 10px;
 border-radius:6px;font-size:12px;line-height:1.5;display:none;z-index:10;white-space:nowrap}
table{border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:5px 12px;text-align:center;border-bottom:1px solid var(--grid)}
th:first-child,td:first-child{text-align:left}
td.M{background:color-mix(in srgb,var(--car) 18%,transparent)}
td.A{background:color-mix(in srgb,var(--walk) 22%,transparent)}
td.off{color:var(--text-2)}
</style></head><body><main>
<h1>Route and shift plan</h1>
<p class="sub" id="week"></p>
<div class="bar"><div class="tabs" role="tablist" id="tabs"></div>
 <div class="tabs" role="tablist" id="views" aria-label="View">
  <button role="tab" data-v="caregiver">Caregiver view</button><button role="tab" data-v="patient">Patient view</button>
 </div></div>
<div class="tiles" id="tiles"></div>
<div class="legend">
 <span><i class="sw" style="background:var(--car)"></i>visit, caregiver by car</span>
 <span><i class="sw" style="background:var(--walk)"></i>visit, caregiver on foot</span>
 <span id="lg-shift"><i class="sw" style="background:var(--shift)"></i>shift</span>
 <span><i class="sw" style="height:2px;background:var(--window)"></i>time window of the visit</span>
 <span><i class="sw" style="border:2px solid var(--late)"></i>late (! = minutes)</span>
 <span id="lg-k" hidden>C3 = caregiver 3, C3+C7 = double visit</span>
</div>
<div id="gantt"></div>
<h2>Weekly shift plan</h2>
<div id="plan"></div>
<h2>Patient locations</h2>
<div class="legend" id="map-legend"></div>
<div id="map"></div>
<p class="sub">Synthetic addresses (A11, I2): random point around the area center, seed 42. Filled = has jobs in the weekly plan,
 ring = patient without a regular job. Size = jobs per week. Map background: © OpenStreetMap contributors (ODbL).</p>
<div id="tip"></div>
</main>
<script>
const D = __DATA__;
const $ = id => document.getElementById(id);
const hm = m => String(Math.floor(m/60)).padStart(2,"0")+":"+String(m%60).padStart(2,"0");
const W = D.week;
$("week").textContent = `Week: travel time ${Math.round(W.travel_time||0)} min · tardiness ${Math.round(W.tardiness_sum||0)} min `+
  `(max ${Math.round(W.tardiness_max||0)}) · overtime ${Math.round(W.overtime||0)} min · waiting ${Math.round(W.waiting_time||0)} min`+
  (W.caregivers_per_patient && W.caregivers_per_patient.mean != null ? ` · caregivers per patient ${W.caregivers_per_patient.mean} (max ${W.caregivers_per_patient.max})` : "")+
  (W.core_team_share != null ? ` · core team visits ${Math.round(100*W.core_team_share)} %` : "")+
  ` · understaffing U = ${D.U}`;

function tiles(day){
  const k = D.kpis[day]||{};
  const items = [["visits",k.n_jobs],["caregivers",k.n_nurses],["travel time (min)",k.travel_total],
    ["tardiness (min)",k.tard_sum],["max. tardiness",k.tard_max],["overtime (min)",k.OT_total],["waiting (min)",k.wait_total],["cost f",k.cost]];
  $("tiles").innerHTML = items.map(([l,v])=>`<div class="tile"><div class="v">${v==null?"–":Math.round(v)}</div><div class="l">${l}</div></div>`).join("");
}

function gantt(day){
  const jobs = D.jobs.filter(j=>j.day===day);
  const pIdx = D.plan.cols.indexOf(day);
  const nurses = [...new Set(jobs.map(j=>j.caregiver))];
  D.plan.rows.forEach((r,i)=>{const k=i+1; if(D.plan.cells[i][pIdx]!=="off" && !nurses.includes(k)) nurses.push(k)});
  nurses.sort((a,b)=>a-b);
  const t0 = 480, t1 = Math.max(1200, ...jobs.map(j=>Math.ceil(j.e/60)*60));
  const L=jobs.some(j=>j.ride)?170:96, R=16, T=24, rowH=38, w=Math.max(700,$("gantt").clientWidth||1100);  // wider labels for "rides with"
  const h = T + nurses.length*rowH + 8;
  const x = m => L + (m-t0)/(t1-t0)*(w-L-R);
  let s = `<svg width="${w}" height="${h}" role="img" aria-label="Route plan ${day}">`;
  for(let m=t0;m<=t1;m+=60){
    s+=`<line x1="${x(m)}" x2="${x(m)}" y1="${T-4}" y2="${h-8}" stroke="var(--grid)"/>`+
       `<text x="${x(m)}" y="${T-10}" text-anchor="middle">${hm(m)}</text>`;
  }
  nurses.forEach((k,i)=>{
    const y = T + i*rowH, sh = D.plan.cells[k-1]?.[pIdx];
    const mode = (jobs.find(j=>j.caregiver===k)||{}).mode, rw = (jobs.find(j=>j.caregiver===k)||{}).ride;
    s+=`<text class="row-label" x="8" y="${y+rowH/2-2}">Caregiver ${k}</text>`+
       `<text x="8" y="${y+rowH/2+12}">${sh||""}${mode?(mode==="car"?" · car":" · on foot"):""}${rw?` · rides with ${rw}`:""}</text>`;
    if(D.shifts[sh]){const [a,b]=D.shifts[sh];
      s+=`<rect x="${x(a)}" y="${y+3}" width="${x(b)-x(a)}" height="${rowH-6}" rx="4" fill="var(--shift)"/>`;}
  });
  jobs.forEach((j,n)=>{
    const i = nurses.indexOf(j.caregiver), y = T + i*rowH, late = j.tard>0;
    s+=`<line x1="${x(j.a)}" x2="${x(j.b)}" y1="${y+rowH-9}" y2="${y+rowH-9}" stroke="var(--window)" stroke-width="2"/>`;
    s+=`<rect class="job" data-n="${n}" x="${x(j.s)+1}" y="${y+7}" width="${Math.max(3,x(j.e)-x(j.s)-2)}" height="${rowH-20}" rx="3"
        fill="var(--${j.mode==="car"?"car":"walk"})" ${late?'stroke="var(--late)" stroke-width="2"':""}/>`;
    if(late) s+=`<text x="${x(j.e)+2}" y="${y+16}" style="fill:var(--late);font-weight:600">!${Math.round(j.tard)}</text>`;
  });
  s+="</svg>";
  $("gantt").innerHTML = s;
  bindTips(jobs);
}

function bindTips(jobs){
  const tip = $("tip");
  $("gantt").querySelectorAll(".job").forEach(el=>{
    const j = jobs[+el.dataset.n];
    el.addEventListener("mousemove",ev=>{
      tip.innerHTML = `<b>Job ${j.job}</b> · patient ${j.patient}<br>caregiver ${j.caregiver}, position ${j.pos} (${j.mode==="car"?"car":"on foot"})<br>`+
        `window ${j.window} · ${j.slot}<br>visit ${j.start}–${j.end} (${j.duration} min)<br>caregivers required q = ${j.q}`+
        (j.tard>0?`<br><b>tardiness ${Math.round(j.tard)} min</b>`:"");
      tip.style.display="block";
      const tx = Math.min(ev.clientX+14, innerWidth-tip.offsetWidth-8);
      tip.style.left=tx+"px"; tip.style.top=(ev.clientY+14)+"px";
    });
    el.addEventListener("mouseleave",()=>tip.style.display="none");
  });
}

function patients(day){
  const jobs = D.jobs.filter(j=>j.day===day);
  const first = {};
  jobs.forEach(j=>first[j.patient]=Math.min(first[j.patient]??1e9, j.s));
  const pats = Object.keys(first).sort((p,q)=>
    (D.areas[p]||"").localeCompare(D.areas[q]||"") || first[p]-first[q]);
  const byJob = {};                                   // q = 2: two rows in routes.csv, one visit
  jobs.forEach((j,n)=>(byJob[j.job] ??= []).push(n));
  const t0 = 480, t1 = Math.max(1200, ...jobs.map(j=>Math.ceil(j.e/60)*60));
  const L=130, R=16, T=24, rowH=26, w=Math.max(700,$("gantt").clientWidth||1100);
  const h = T + pats.length*rowH + 8;
  const x = m => L + (m-t0)/(t1-t0)*(w-L-R);
  let s = `<svg width="${w}" height="${h}" role="img" aria-label="Visits per patient ${day}">`;
  for(let m=t0;m<=t1;m+=60){
    s+=`<line x1="${x(m)}" x2="${x(m)}" y1="${T-4}" y2="${h-8}" stroke="var(--grid)"/>`+
       `<text x="${x(m)}" y="${T-10}" text-anchor="middle">${hm(m)}</text>`;
  }
  let prevArea = null;
  pats.forEach((p,i)=>{
    const y = T + i*rowH, area = D.areas[p]||"";
    if(i%2) s+=`<rect x="0" y="${y}" width="${w}" height="${rowH}" fill="var(--surface-2)"/>`;
    if(area!==prevArea && i) s+=`<line x1="0" x2="${w}" y1="${y}" y2="${y}" stroke="var(--text-2)"/>`;
    s+=`<text class="row-label" x="8" y="${y+rowH/2+4}">${p}</text>`+
       (area!==prevArea?`<text x="52" y="${y+rowH/2+4}">${area}</text>`:"");
    prevArea = area;
  });
  let labels = "";                                    // draw last so that no bar hides them
  Object.values(byJob).forEach(ns=>{
    const js = ns.map(n=>jobs[n]), j0 = js[0], y = T + pats.indexOf(j0.patient)*rowH;
    const bh = (rowH-12)/js.length;
    s+=`<line x1="${x(j0.a)}" x2="${x(j0.b)}" y1="${y+rowH-4}" y2="${y+rowH-4}" stroke="var(--window)" stroke-width="2"/>`;
    js.forEach((j,k)=>{
      s+=`<rect class="job" data-n="${ns[k]}" x="${x(j.s)+1}" y="${y+5+k*bh}" width="${Math.max(3,x(j.e)-x(j.s)-2)}"
          height="${bh-(js.length>1?1:0)}" rx="2" fill="var(--${j.mode==="car"?"car":"walk"})"
          ${j.tard>0?'stroke="var(--late)" stroke-width="2"':""}/>`;
    });
    const end = Math.max(...js.map(j=>j.e)), late = Math.max(...js.map(j=>j.tard));
    labels+=`<text class="lbl" x="${x(end)+4}" y="${y+rowH/2+3}" style="fill:var(--text)">${js.map(j=>"C"+j.caregiver).join("+")}</text>`;
    if(late>0) labels+=`<text class="lbl" x="${x(end)+8+js.length*22}" y="${y+rowH/2+3}" style="fill:var(--late);font-weight:600">!${Math.round(late)}</text>`;
  });
  s+=labels+"</svg>";
  $("gantt").innerHTML = s;
  bindTips(jobs);
}

function map(){
  const P = D.points, pats = P.filter(p=>p.patient!=="0"), dep = P.find(p=>p.patient==="0"), B = D.basemap;
  const areas = [...new Set(pats.map(p=>p.area))].sort();
  const col = a => `var(--c${areas.indexOf(a)+1})`;
  // Web Mercator in tile units, as used by OSM
  const z = B ? B.z : 15, n = 2**z;
  const tx = lon => (lon+180)/360*n, ty = lat => (1 - Math.asinh(Math.tan(lat*Math.PI/180))/Math.PI)/2*n;
  const box = B ? B.box : [Math.min(...P.map(p=>tx(p.lon)))-.3, Math.min(...P.map(p=>ty(p.lat)))-.3,
                           Math.max(...P.map(p=>tx(p.lon)))+.3, Math.max(...P.map(p=>ty(p.lat)))+.3];
  const W = Math.min(900, $("map").clientWidth||900), sc = W/(box[2]-box[0]), H = (box[3]-box[1])*sc;
  const X = p => (tx(p.lon)-box[0])*sc, Y = p => (ty(p.lat)-box[1])*sc;
  const kmPx = sc / (40075*Math.cos(38.72*Math.PI/180)/n);   // pixels per km
  let s = `<svg width="${W}" height="${H}" role="img" aria-label="Map of patient locations" style="border-radius:8px">`;
  if(B) B.tiles.forEach(t=>{
    s += `<image href="${t.src}" x="${(t.x-box[0])*sc}" y="${(t.y-box[1])*sc}" width="${sc+.5}" height="${sc+.5}" opacity=".9"/>`;
  });
  pats.forEach(p=>{
    const r = p.jobs ? 4 + Math.sqrt(p.jobs)*1.5 : 5;
    s += `<circle class="job pt" data-i="${P.indexOf(p)}" cx="${X(p)}" cy="${Y(p)}" r="${r}"
      fill="${p.jobs?col(p.area):"#fff"}" stroke="${p.jobs?"#fff":col(p.area)}" stroke-width="${p.jobs?1.5:2.5}"/>`;
  });
  areas.forEach(a=>{                                    // direct label at the area centroid
    const q = pats.filter(p=>p.area===a), cx = q.reduce((t,p)=>t+X(p),0)/q.length, cy = Math.min(...q.map(Y));
    s += `<text class="mlbl" x="${cx}" y="${cy-12}" text-anchor="middle">${a}</text>`;
  });
  if(dep){ const dx=X(dep), dy=Y(dep), right = dx>W-120;
    s += `<path d="M${dx},${dy-11} L${dx+3},${dy-3} L${dx+11},${dy-3} L${dx+4},${dy+2} L${dx+7},${dy+10} L${dx},${dy+5} L${dx-7},${dy+10} L${dx-4},${dy+2} L${dx-11},${dy-3} L${dx-3},${dy-3}Z"
      fill="#191919" stroke="#fff" stroke-width="1.5"/>
      <text class="mlbl" x="${right?dx-15:dx+15}" y="${dy+4}" text-anchor="${right?"end":"start"}">Depot (APOIO)</text>`; }
  s += `<rect x="10" y="${H-30}" width="${kmPx+20}" height="22" rx="4" fill="#fff" opacity=".85"/>
        <line x1="20" x2="${20+kmPx}" y1="${H-14}" y2="${H-14}" stroke="#191919" stroke-width="2"/>
        <text x="${20+kmPx/2}" y="${H-18}" text-anchor="middle" style="fill:#191919">1 km</text>`;
  if(B) s += `<text x="${W-6}" y="${H-6}" text-anchor="end" style="fill:#333;font-size:10px;paint-order:stroke;stroke:#fff;stroke-width:3px">© OpenStreetMap contributors</text>`;
  s += `</svg>`;
  $("map").innerHTML = s;
  $("map-legend").innerHTML = areas.map(a=>`<span><i class="sw" style="background:${col(a)};border-radius:50%;width:10px"></i>${a} (${pats.filter(p=>p.area===a).length})</span>`).join("")+
    `<span><i class="sw" style="border:2px solid var(--text-2);border-radius:50%;width:10px;background:none"></i>no job</span>`;
  const tip = $("tip");
  $("map").querySelectorAll(".pt").forEach(el=>{
    const p = P[+el.dataset.i];
    el.addEventListener("mousemove",ev=>{
      tip.innerHTML = `<b>patient ${p.patient}</b> · ${p.area}<br>${p.jobs} jobs per week<br>${p.lat.toFixed(4)}, ${p.lon.toFixed(4)}`;
      tip.style.display="block"; tip.style.left=Math.min(ev.clientX+14, innerWidth-tip.offsetWidth-8)+"px"; tip.style.top=(ev.clientY+14)+"px";
    });
    el.addEventListener("mouseleave",()=>tip.style.display="none");
  });
}

function planTable(){
  const P = D.plan;
  $("plan").innerHTML = `<table><thead><tr><th></th>${P.cols.map(c=>`<th>${c}</th>`).join("")}</tr></thead><tbody>`+
    P.rows.map((r,i)=>`<tr><td>${r}</td>${P.cells[i].map(c=>`<td class="${c}">${c}</td>`).join("")}</tr>`).join("")+
    `</tbody></table><p class="sub">M = morning shift (${D.shifts.M.map(hm).join("–")}), A = afternoon shift (${D.shifts.A.map(hm).join("–")}), off = day off</p>`;
}

let cur = D.days[0], view = "caregiver";
function draw(){ (view==="caregiver" ? gantt : patients)(cur); }
function show(day){
  cur = day;
  $("tabs").querySelectorAll("button").forEach(b=>b.setAttribute("aria-selected", b.dataset.d===day));
  $("views").querySelectorAll("button").forEach(b=>b.setAttribute("aria-selected", b.dataset.v===view));
  $("lg-shift").hidden = view!=="caregiver"; $("lg-k").hidden = view==="caregiver";
  tiles(day); draw();
}
$("tabs").innerHTML = D.days.map(d=>`<button role="tab" data-d="${d}">${d}</button>`).join("");
$("tabs").addEventListener("click",e=>{if(e.target.dataset.d) show(e.target.dataset.d)});
$("views").addEventListener("click",e=>{if(e.target.dataset.v){view=e.target.dataset.v; show(cur)}});
addEventListener("resize",draw);
planTable(); map(); show(cur);
</script></body></html>"""


def travel_matrix_html(resdir: str, prm: DataParams | None = None) -> str:
    """Travel-time matrix between all locations (depot + patients) as an HTML table.

    Above the diagonal: car time in bold (incl. parking; within the same area the shorter
    of car and walking, A12). Below the diagonal: walking time. Both matrices are
    symmetric (I1), so one triangle each is enough. Computed with the current config.py
    from the coordinates in nodes.csv. Returns the path of the written file.
    """
    nodes = pd.read_csv(os.path.join(resdir, "nodes.csv"))
    car, walk = travel_matrices(nodes, prm or DataParams())
    labels = ["Depot" if p == 0 else f"P{p}" for p in nodes["patient"]]
    areas = nodes["area"].tolist()
    n = len(nodes)
    head = "".join(f'<th title="{areas[j]}">{labels[j]}</th>' for j in range(n))
    rows = []
    for i in range(n):
        cells = []
        for j in range(n):
            if i == j:
                cells.append('<td class="d">–</td>')
            elif j > i:
                cells.append(f"<td><b>{car[i, j]}</b></td>")
            else:
                cells.append(f'<td class="w">{walk[i, j]}</td>')
        rows.append(f'<tr><th title="{areas[i]}">{labels[i]}</th><td class="a">{areas[i]}</td>{"".join(cells)}</tr>')
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Travel-time matrix</title><style>
body{{font:12px system-ui,sans-serif;margin:16px;color:#222}}
table{{border-collapse:collapse}} td,th{{border:1px solid #ddd;padding:2px 5px;text-align:right}}
thead th{{position:sticky;top:0;background:#f4f4f4}} tbody th{{position:sticky;left:0;background:#f4f4f4}}
td.d{{background:#eee;color:#999;text-align:center}} td.w{{color:#666}} td.a{{text-align:left;color:#666}}
</style></head><body>
<h2>Travel times in minutes ({n - 1} patients + depot)</h2>
<p><b>Bold, above the diagonal: car</b> (incl. {(prm or DataParams()).park_time} min parking; within the same area
the shorter of car and walking). Below the diagonal: walking. Row/column = from/to (matrices are symmetric).</p>
<table><thead><tr><th></th><th>area</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>
</body></html>"""
    out = os.path.join(resdir, "travel_matrix.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    return out


def render(resdir: str) -> list[str]:
    """Writes routes.html and travel_matrix.html into resdir; also called by main.py."""
    data = load(resdir)
    out = os.path.join(resdir, "routes.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False)))
    return [out, travel_matrix_html(resdir)]


def main():
    ap = argparse.ArgumentParser(description="render the results as HTML")
    ap.add_argument("--dir", default=os.path.join(HERE, "results"))
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    paths = render(a.dir)
    for p in paths:
        print(f"written: {p}")
    if not a.no_open:
        webbrowser.open("file://" + paths[0])


if __name__ == "__main__":
    main()
