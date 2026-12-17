"""Build the static teaching viewer using only the fixed synthetic cases.

Run from the project root with python tools/build_demo.py. All numerical work
occurs during the build. The viewer has no API, file uploads or review controls.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
from html.parser import HTMLParser
import re
import shutil
import subprocess
import sys

os.environ["OPENBLAS_NUM_THREADS"] = os.environ["OMP_NUM_THREADS"] = "1"
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np

from lab import __version__
from lab.intake import inspect_scan
from lab.physics import analyze
from lab.research import run

NAMES = ("clean", "deceptive", "ambiguous", "asymmetric-a", "asymmetric-b")
EXPECTED = ("model-supported", "invalid", "inconclusive", "model-supported", "model-supported")
DISPLAY = ("Clean scan", "Deceptive scan", "Unknown temperature", "Asymmetric A", "Asymmetric B",
           "Group error 0.002", "Group error 0.003")


def build_payload():
    columns, cases = [], []

    def intern(values):
        for i, column in enumerate(columns):
            if values == column:
                return i
        columns.append(values)
        return len(columns)-1

    for name, outcome in zip(NAMES, EXPECTED):
        scan = (ROOT / "fixtures" / (name+".csv")).read_bytes()
        manifest = (ROOT / "fixtures" / (name+".json")).read_bytes()
        check, samples = inspect_scan(scan, manifest)
        if (check["metadata"].get("source") != "synthetic" or check["rows"] != 1601
                or check["metadata"]["direction"] != "ascending"
                or hashlib.sha256(scan).hexdigest() != check["metadata"]["scan_sha256"]):
            raise ValueError("Unexpected fixture contract")
        # The two rejected traces remain available for read-only inspection.
        # Their raw values are never sent into the power solver.
        trace = np.loadtxt(io.BytesIO(scan), delimiter=",", skiprows=1)
        d = {k: check[k] for k in ("outcome", "reason", "next_test", "raw_sha256", "metadata_sha256",
                                   "rows", "error_abs", "lines", "code")}
        d.update(name=name, columns=[intern(col.tolist()) for col in trace.T])
        if check["outcome"] == "ready":
            result = analyze(samples, check["error_abs"])
            for key in ("outcome", "reason", "next_test", "gain_pct", "power_aw", "power", "heat",
                        "sensitivity_pct", "condition", "residual", "profile", "assumptions", "reference"):
                d[key] = result[key]
            d.update(grid_delta=result["numerical"]["grid_max_delta"],
                     jacobian_error=result["numerical"]["jacobian_max_error"],
                     starts=len(result["candidates"]), refits=len(result["refits"]),
                     current_pa=result["ledger"]["current_pa"], benchmark_aw=result["ledger"]["benchmark_aw"])
            if "leakage_sensitivity" in result:
                check = result["leakage_sensitivity"]
                d["loss_direction"] = check["direction"]
                d["loss_cases"] = [{k:row[k] for k in ("multiplier","gain_pct","sensitivity_pct","direction")}
                                   for row in check["cases"]]
            plot = np.array(result["plot"])
            if not np.array_equal(trace, plot[:, :3]):
                raise ValueError("Plot cannot be traced to input rows")
            d["columns"].extend(intern(col.tolist()) for col in plot[:, 3:].T)
            if name == "clean":
                demo = result["width_demo"]
                d["width"] = {k: demo[k] for k in ("observed_10_90_uev", "naive_gain_pct", "fitted_gain_pct")}
        if d["outcome"] != outcome:
            raise ArithmeticError("Fixture classification has changed")
        cases.append(d)
    if (cases[1]["lines"] != [602] or cases[2]["raw_sha256"] != cases[0]["raw_sha256"]
            or cases[3]["columns"][1:3] != cases[4]["columns"][1:3][::-1]
            or not cases[0]["width"]["naive_gain_pct"] < 0 < cases[0]["gain_pct"]):
        raise ArithmeticError("The expected synthetic experiments have changed")
    for name in ("voltage-002", "voltage-003"):
        d = run(name)
        cases.append({**d, "name": name})
    if cases[5]["outcome"] != "model-supported" or cases[6]["outcome"] != "inconclusive":
        raise ArithmeticError("Unexpected voltage intervals")
    return {"version": __version__, "columns": columns, "cases": cases,
            "equal": run("equal-scan")["details"]["pairs"][0], "titles": DISPLAY}


CSS = """
.shell{max-width:1160px} .header .shell{padding:0;height:59px;flex-wrap:nowrap}
.brand svg{width:34px;height:34px}
#bar .shell{display:flex;align-items:center;gap:10px;padding-block:10px}
#bar select{max-width:340px;flex:1;min-width:0;font-size:15px}
#bar button{height:40px}
#counter{margin-left:auto;color:var(--dim);font:13px var(--mono)}
.hero{display:flex;justify-content:space-between;align-items:center;gap:18px;margin-bottom:19px}
.hero p{margin-top:5px;color:var(--dim)}
.hero .read{flex:none;font:600 clamp(24px,3vw,38px)/1.2 var(--font);color:var(--teal);letter-spacing:-.9px}
.hero .hold{color:var(--rust)}.hero small{font:13px var(--font);letter-spacing:0;margin-top:5px}
.plot-head select{min-height:38px}.plot-head h2{font-size:17px}
#plot{width:100%;overflow:hidden}#plot svg{touch-action:pan-y}
.legend{margin-bottom:15px}.legend span:last-child{font-size:12px}
#sampleBar{display:flex;align-items:center;gap:10px;padding-top:9px}
#slider{min-width:50px;flex:1;width:100%;accent-color:var(--teal);padding:0;min-height:33px}
#sampleBar button{font-size:19px;width:39px}
.splash{margin:12px 0 0;color:var(--dim)}
.audit p{font-size:13px}.note{font-size:13px;color:var(--dim);margin:15px 2px}
.row{display:flex;justify-content:space-between;gap:12px;align-items:center;padding:11px 0;border-bottom:1px solid var(--line);font-size:13px}
.row strong{font:600 14px var(--mono);text-align:right}
.row:last-child{border:0}.pair{font-size:12px;color:var(--dim)} .tag{color:var(--teal)}
.facts{margin-top:13px;display:grid;grid-template-columns:1fr 1fr;gap:10px}
.fact{background:var(--light);padding:12px;border-radius:8px}
.fact strong{display:block;font:600 18px var(--mono)}.fact small{font-size:12px}
aside h3{font-size:15px}aside h2{margin-top:13px}
.card-top{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
.research{display:block;width:100%;text-align:left;justify-content:flex-start;margin:10px 0;padding:13px;white-space:normal;}
.research svg{display:block;width:100%;height:auto;max-width:600px}
.research em{font-style:normal;font-weight:400;font-size:12px}
.research[aria-pressed=true]{background:#eff9f6;border-color:var(--teal)}
.research b{display:block;margin-bottom:3px}#evidence pre{max-height:none}
#evidence code{font-size:11px;display:block;word-break:break-all}
footer{padding:12px 0 24px;border-top:1px solid var(--line);font-size:12px;color:var(--dim)}
main{padding-bottom:15px} details{margin-top:12px}
@media(max-width:760px){
 .hero{display:block;margin-bottom:13px}.hero .read{display:flex;align-items:center;gap:12px;margin-top:10px;font-size:25px;flex-wrap:wrap}
 .hero small{margin:0;font-size:12px} h1{font-size:23px}.hero p{font-size:13px}
 .local b,#counter,.nav-label,.nav-text{display:none}
 #bar select{font-size:14px;max-width:none;padding-inline:8px}
 #bar .shell{gap:7px} #bar button{width:42px;padding:6px}
 #bar button svg{width:20px;height:20px}
 .shell{width:calc(100% - 24px)}.header .shell{height:51px}
 .brand{gap:5px}.brand svg{width:28px;height:28px}.local{font-size:11px}
 .row strong{font-size:13px}.row{font-size:12px}
 .legend{font-size:11px}.splash{font-size:12px}
 .controls{gap:7px}.plot-head select{font-size:13px}
}
@media(max-width:370px){.local{font-size:10px;gap:4px}.shell{width:calc(100% - 16px)}
 .header .shell{gap:7px}.hero .read{font-size:21px}}
"""

HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; connect-src 'none'; script-src 'sha256-__HASH__'; style-src 'sha256-__STYLEHASH__'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>Isotherm · Offline synthetic examples</title>
<style>__CSS__</style>
</head>
<body>
<header class="header"><div class="shell"><div class="brand">__MARK__ Isotherm</div>
<div class="local"><span></span>Offline · Synthetic · Read only</div></div></header>
<div id="bar"><div class="shell">
<label for="case" class="nav-label">Example</label>
<select id="case" aria-label="Choose a synthetic example">__OPTIONS__</select>
<span id="counter"></span>
<button id="previous" aria-label="Previous example"><svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3L5 8L10 13" fill="none" stroke="currentColor" stroke-width="2"/></svg><span class="nav-text">Previous</span></button>
<button id="next" class="primary" aria-label="Next example"><span class="nav-text">Next</span><svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3L11 8L6 13" fill="none" stroke="currentColor" stroke-width="2"/></svg></button>
</div></div>
<main class="shell">
<div id="hero" class="hero" aria-live="polite"><h1>Thermal replay</h1></div>
<div class="split"><section class="panel plot" id="graph"><h2>Synthetic examples</h2>__STATIC__</section>
<aside class="panel" id="verdict"><h2>What changes the decision</h2><p>__FALLBACK__</p></aside></div>
<section class="panel audit" id="evidence"><p>Open this file in a browser with JavaScript enabled for the interactive plots.</p></section>
<p class="note">This file displays precomputed examples. Use the offline workbench for import, replay, review and export. No laboratory data or independent approvals are included.</p>
</main>
<footer class="shell">Synthetic · Isotherm __VERSION__ · Simulated measurements only</footer>
<script>__JS__</script>
</body></html>
"""


def _chart():
    """Reuse the workbench's real chart and add a local magnifier for the bad row."""
    source = (ROOT/"web/chart.js").read_text().split("\n", 1)[1].replace("export ", "")
    substitutions = [
        ("let index = nearest(rows, 0)", "let index = trace.fault ?? nearest(rows, 0)"),
        ("const low = focus ? -4", "const zoom = range.value === 'fault';\n    const low = zoom ? rows[trace.fault-10][0] : focus ? -4"),
        ("high = focus ? 6", "high = zoom ? rows[trace.fault+10][0] : focus ? 6"),
        ("const y = v => base - v * (base - top);", "const y = v => base - v * (base - top) / (zoom ? .005 : 1);"),
        ("for (const mark of [0,.25,.5,.75,1])", "for (const mark of (zoom ? [0,.001,.002,.003,.004,.005] : [0,.25,.5,.75,1]))"),
        ("num(mark,2)", "num(mark,zoom ? 3 : 2)"),
        ("num(mark,focus?0:1)", "num(mark,zoom?2:focus?0:1)"),
        ("Array.from({length:5},(_,i)=>low+(high-low)*i/4)", "Array.from({length:zoom?3:5},(_,i)=>low+(high-low)*i/(zoom?2:4))"),
        ("'No diagnostic fit available'", "zoom ? 'Magnified near CSV line 602' : 'No fit • intake stopped'"),
        ("index = Math.max(first,Math.min(last,i));", """index = Math.max(first,Math.min(last,i));
      $('slider').min = first; $('slider').max = last; $('slider').value = index;
      $('backRow').disabled = index <= first; $('forwardRow').disabled = index >= last;"""),
        ("host.setAttribute('aria-valuetext', entries.join(', '));", """host.setAttribute('aria-valuetext', entries.join(', '));
      $('slider').setAttribute('aria-valuetext', entries.join(', '));"""),
        ("const observer = new ResizeObserver(render);", """$('slider').oninput = e => drawCursor(Number(e.target.value));
  $('backRow').onclick = () => drawCursor(index-1);
  $('forwardRow').onclick = () => drawCursor(index+1);
  const observer = new ResizeObserver(render);"""),
        ("channels.onchange = range.onchange = render;", """channels.onchange = render;
  range.onchange = () => { if (range.value === 'fault') index = trace.fault; render(); };"""),
        ("rows.findLastIndex(p => p[0] <= high)", "rows.length - 1 - [...rows].reverse().findIndex(p => p[0] <= high)"),
    ]
    for before, after in substitutions:
        if source.count(before) != 1:
            raise ValueError(f"Review viewer after chart change at {before}")
        source = source.replace(before, after)
    return source


SCRIPT = r"""
const {cases, columns, titles, equal} = payload;
const heading = [
  'Thermal broadening changes the decision',
  'A single sample fails the thermal check',
  'One trace supports opposite predictions',
  'Asymmetric routing · A',
  'Asymmetric routing · B',
  'The voltage screen stays above zero',
  'The voltage screen crosses zero'
];
const summary = [
  'The scan looks wider than the underlying filter. Using its apparent width reverses the predicted gain.',
  'The transmission is within range, but the jump at line 602 is too sharp for the declared thermal kernel.',
  'These are the same CSV bytes as the clean case. Independent electron temperature evidence is missing.',
  'The t channel opens first. Swap the channels in the next example to see the effect on fitted power.',
  'The r channel opens first. Reversing the two columns changes the electrical prediction.',
  'A separate model uses island voltages and a grouped routing bound. It does not fit the conductance trace.',
  'An increase of 0.001 in the allowed grouped error makes the sign unresolved.'
];
const why = ['Check the width assumption','Reject this import','Withhold the decision','Check channel polarity',
             'Check channel polarity','Conditional voltage result','Withhold the decision'];
const label = ['Gain over elastic reference','CSV line 602','Temperature unresolved','Gain over elastic reference',
               'Gain over elastic reference','Conditional gain range','Conditional gain range'];
const line = (key, value) => `<div class="row"><span>${esc(key)}</span><strong>${esc(value)}</strong></div>`;
const fact = (key, value) => `<div class="fact"><small>${esc(key)}</small><strong>${esc(value)}</strong></div>`;
const list = values => `<ul>${values.map(t=>`<li>${esc(t)}</li>`).join('')}</ul>`;
const disclosure = (name, content) => `<details><summary>${esc(name)}</summary>${content}</details>`;
const digest = (name, value) => `<p>${esc(name)}</p><code>${esc(value)}</code>`;
const hint = i => `<p class="splash">${esc(summary[i])}</p>`;
let removePlot = () => {};
function choose(i) {
  $('case').value = String(i);
  render();
}
function intervalPlot(d, current) {
  const low = -2, high = 10, x = val => 16+(val-low)*25;
  const [lo,hi] = d.interval_pct;
  const hue = d.outcome==='inconclusive' ? '#914412' : '#006f68';
  const ticks = [-2,0,2,4,6,8,10].map(v => `<text text-anchor="middle" x="${x(v)}" y="54" font-size="11" fill="#526975">${v}%</text>`).join('');
  return `<button class="research" data-case="${cases.indexOf(d)}" aria-pressed="${current===d}">
    <b>Group error ${num(d.details.group_error,3)} · ${esc(d.outcome)}</b>
    <em>${interval(d.interval_pct,3)}</em>
    <svg viewBox="0 0 332 60" aria-hidden="true">
      <rect x="16" y="12" width="300" height="21" rx="3" fill="#e4ebed"/>
      <line x1="${x(0)}" x2="${x(0)}" y1="3" y2="41" stroke="#203d46" stroke-width="1.7" stroke-dasharray="4 2"/>
      <path d="M${x(lo)} 22H${x(hi)}" stroke="${hue}" stroke-width="5"/>
      <path d="M${x(lo)} 14v16 M${x(hi)} 14v16" stroke="${hue}" stroke-width="3"/>
      ${ticks}</svg></button>`;
}
function scanPlot(d) {
  const cols = d.columns.map(index => columns[index]);
  const trace = {plot:cols[0].map((_,i)=>cols.map(c=>c[i])), plot_lines:cols[0].map((_,i)=>i+2)};
  $('graph').innerHTML = chartMarkup.replace('<div id="cursor"', `<div id="sampleBar">
    <button id="backRow" aria-label="Previous sample">−</button>
    <input id="slider" type="range" step="1" aria-label="Inspect sample">
    <button id="forwardRow" aria-label="Next sample">+</button></div><div id="cursor"`);
  if (d.name==='deceptive') {
    trace.fault = d.lines[0] - 2;
    $('range').add(new Option('Fault region','fault',true,true),0);
    $('range').value = 'fault';
  }
  removePlot = installChart(trace,d.error_abs);
}
function explain(i,d) {
  if (i===0) return line('Direct simulation',pct(d.width.fitted_gain_pct))+
    line('Scan replay',pct(d.gain_pct))+line('Naive width',pct(d.width.naive_gain_pct))+
    `<p>At 8 mK, the 10–90% transition spans ${num(d.width.observed_10_90_uev)} µeV. Interpreting that span as intrinsic makes this filter appear too broad.</p>`+
    `<div class="facts">${fact('Model power',num(d.power_aw,3)+' aW')}${fact('Elastic ceiling',num(d.benchmark_aw,3)+' aW')}</div>`;
  if (i===1) {
    const t = columns[d.columns[1]], j=d.lines[0]-2;
    return [j-1,j,j+1].map(k=>line('t at line '+(k+2),sci(t[k]))).join('')+
     '<p>Intake stopped before fitting. The spike was left in place. Switch to Full scan to see how easily it disappears at the full scale.</p>';
  }
  if (i===2) return '<p>All 1,601 samples are affected. No temperature was selected and no power was assigned to this scan.</p>'+
    disclosure('Explore two synthetic explanations', '<p>In a separate logistic simulation, exchanging thermal and intrinsic widths gives the same scan with different power predictions.</p>'+
    equal.models.map(m=>line(num(m.scan_mK,3)+' mK · '+num(m.width_uev,3)+' µeV',pct(m.gain_pct))).join('')+
    `<p>Maximum scan difference over the 641-point diagnostic grid is ${sci(equal.max_abs_scan_difference)}. Both predictions assume the same 16 and 32 mK operating reservoirs and illustrative losses.</p>`);
  if (i<5) return line('t first · A',pct(cases[3].gain_pct))+line('r first · B',pct(cases[4].gain_pct))+
    `<p>The same curves in opposite columns change predicted gain by ${num(cases[4].gain_pct-cases[3].gain_pct)} percentage points. Verify direction with an asymmetric control.</p>
    <div class="facts">${fact('Model power',num(d.power_aw,3)+' aW')}${fact('Current',num(d.current_pa,3)+' pA')}</div>`;
  return line('Group error',num(d.details.group_error,3))+line('Lower gain',pct(d.interval_pct[0]))+
    line('Upper gain',pct(d.interval_pct[1]))+
    '<p>The bound covers the sum of H,A to H,A probabilities at each energy. A single port’s reflection cannot supply this bound.</p>';
}
function audit(i,d) {
  let content = '<h2>Evidence and limits</h2>';
  if (i>=5) {
    content += '<p>Separate voltage model · Both island potential and temperature ranges enter the result. Independent review is pending.</p>';
    content += disclosure('Model assumptions',list(d.assumptions))+
      disclosure('Voltage input and rounding',`<pre>${esc(JSON.stringify(d.details,null,2))}</pre>`)+
      disclosure('Source fingerprints',Object.entries(d.source_hashes).map(([k,v])=>digest(k,v)).join(''));
  } else {
    if (d.gain_pct != null) {
      content += `<p><b>Refit sensitivity ${interval(d.sensitivity_pct,3)}</b> · The four perturbations re-solve both floating contacts. This range has no statistical coverage guarantee. The heat-loss law is illustrative.</p>`;
      if (d.loss_cases) {
        content += '<p><b>Across heat-loss assumptions · '+esc(d.loss_direction)+'</b></p>'+
          disclosure('Compare rebalanced solutions', d.loss_cases.map(c=>
            line(c.multiplier+'× assumed loss',pct(c.gain_pct))+
            '<p>Refits · '+(c.sensitivity_pct ? interval(c.sensitivity_pct,3) : 'unresolved')+' · '+esc(c.direction)+'</p>').join('')+
            '<p>Verify the heat losses at both islands under load before acting on the modeled sign.</p>');
      }
      content += disclosure('Solver checks and units',line('Power · kB²Tc²/h', num(d.power,9))+line('Hot electronic heat · kB²Tc²/h', num(d.heat,9))+
        line('Starting states',d.starts)+line('Maximum balance residual',sci(d.residual))+line('Jacobian condition',num(d.condition,3))+
        line('Jacobian check',sci(d.jacobian_error))+line('Grid disagreement',sci(d.grid_delta))+
        '<p>The overlay is a thermally broadened step fit for inspection. The replay integrates the scan directly.</p>');
      content += disclosure('Reference assumptions',list(d.assumptions));
    } else content+='<p>The thermal replay was blocked before numerical fitting. The displayed trace is the raw synthetic scan.</p>';
    content += disclosure('Source files and checks',line('Acquisition',d.name)+line('Samples',d.rows)+line('Absolute sample error',d.error_abs)+
      line('Intake code',d.code)+digest(d.name+'.csv · SHA-256',d.raw_sha256)+digest(d.name+'.json · SHA-256',d.metadata_sha256)+
      '<p>Fingerprints identify original inputs. They cannot establish authenticity or replace an independent review.</p>');
  }
  return content;
}
function render() {
  removePlot(); removePlot = () => {};
  const i = Number($('case').value), d = cases[i];
  $('previous').disabled = i===0;
  $('next').disabled = i===cases.length-1;
  $('counter').textContent = (i+1)+' / '+cases.length;
  const value = i>=5 ? interval(d.interval_pct) : i===1 ? 'Rejected' : i===2 ? 'Abstain' : pct(d.gain_pct);
  $('hero').innerHTML = `<div><h1>${esc(heading[i])}</h1>${hint(i)}</div>
    <div class="read ${d.outcome!=='model-supported'?'hold':''}">${esc(value)}<small>${esc(label[i])}</small></div>`;
  $('verdict').innerHTML = `<div class="card-top">${badge(d.outcome)}<small>Review pending</small></div><h2>${esc(why[i])}</h2>
    ${explain(i,d)}<div class="notice"><b>Next measurement</b><p>${esc(d.next_test)}</p></div>`;
  $('evidence').innerHTML = audit(i,d);
  if (i<5) return scanPlot(d);
  $('graph').innerHTML = '<h2>Gain versus the elastic reference</h2><p>Select a grouped error to compare both voltage screens. The dashed line marks zero gain.</p>'+
    cases.slice(5).map(c=>intervalPlot(c,d)).join('')+
    '<p class="muted">The intervals assume that both voltage and temperature ranges hold together at the fixed bias.</p>';
  for(const button of $('graph').querySelectorAll('button[data-case]')) {
    button.onclick = () => {const n = Number(button.dataset.case); choose(n); $('graph').querySelectorAll('button')[n-5].focus({preventScroll:true});};
  }
}
$('case').onchange = render;
$('previous').onclick = () => choose(Number($('case').value)-1);
$('next').onclick = () => choose(Number($('case').value)+1);
choose(0);
"""


def _digest(source):
    return base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()


class _StaticAudit(HTMLParser):
    """Audit the serialized markup including inline CSP hashes and raw traces."""
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.csp = ""
        self.options = []
        self.inline = {}

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if "id" in props:
            if props["id"] in self.ids:
                raise ValueError("Duplicate viewer control")
            self.ids.add(props["id"])
        if tag == "meta" and props.get("http-equiv") == "Content-Security-Policy":
            self.csp = props["content"]
        if tag == "option":
            self.options.append(props["value"])
        if set(props) & {"href", "src", "action"} or any(k.startswith("on") for k in props):
            raise ValueError("External link or inline handler")

    def handle_data(self, data):
        if self.lasttag in ("script", "style") and data.strip():
            self.inline[self.lasttag] = data

    def verify(self, document):
        self.feed(document)
        self.close()
        if self.options != list(map(str, range(7))) or set(self.inline) != {"script", "style"}:
            raise ValueError("Incomplete viewer serialization")
        for code in self.inline.values():
            if f"'sha256-{_digest(code)}'" not in self.csp:
                raise ValueError("Content policy does not match final bytes")
        data = self.inline["script"].split("const payload = ", 1)[1]
        blob, _ = json.JSONDecoder().raw_decode(data)
        for case in blob["cases"][:5]:
            raw = np.loadtxt(ROOT/"fixtures"/(case["name"]+".csv"), delimiter=",", skiprows=1)
            plot = np.array([blob["columns"][i] for i in case["columns"][:3]]).T
            if not np.array_equal(plot, raw):
                raise ValueError("Serialized rows do not reproduce the CSV")


def build():
    values = build_payload()
    # This file intentionally contains no operator, review or network code.
    css = (ROOT/"web/style.css").read_text()+CSS
    helpers = (ROOT/"web/ui.js").read_text().replace("export ", "")
    payload = json.dumps(values, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    script = '"use strict";\nconst payload = '+payload+";\n"+helpers+"\n"+_chart()+"\n"+SCRIPT
    mark = (ROOT/"web/mark.svg").read_text().replace('xmlns="http://www.w3.org/2000/svg"', 'aria-hidden="true"')
    options = [f'<option value="{i}">{i+1:02d} · {v}</option>' for i, v in enumerate(DISPLAY)]
    options = ('<optgroup label="Thermal scans">'+"".join(options[:5])+'</optgroup>'
               '<optgroup label="Research · Voltage only">'+"".join(options[5:])+'</optgroup>')
    static = ""
    for name, case in zip(DISPLAY, values["cases"]):
        if case.get("gain_pct") is not None:
            display = f"{case['gain_pct']:+.3f}%"
        elif case.get("interval_pct"):
            display = " to ".join(f"{v:+.2f}%" for v in case["interval_pct"])
        else:
            display = "Invalid · line 602" if case["outcome"] == "invalid" else "Inconclusive"
        static += f'<div class="row"><span>{name}</span><strong>{display}</strong></div>'
    clean = values["cases"][0]
    fallback = (f"Under a fixed model, replay of the synthetic clean case predicts {clean['gain_pct']:+.3f}% "
                f"gain over the elastic reference. Treating the apparent width as intrinsic gives "
                f"{clean['width']['naive_gain_pct']:+.3f}%. No measured result is established.")
    parts = dict(CSS=css, HASH=_digest(script), STYLEHASH=_digest(css), JS=script, MARK=mark, OPTIONS=options,
                 VERSION=__version__, FALLBACK=fallback, STATIC=static)
    result = re.sub(r"__([A-Z]+)__", lambda m: parts[m.group(1)], HTML)
    if (re.search(r"\b(?:https?|file|ws|wss)://|\b(?:src|href|action)\s*=|@import|url\((?!#chartClip\))|\b(?:fetch|eval|import|open)\(",
                  result, re.I) or result.count("</script>") != 1 or len(result.encode()) > 600_000):
        raise ValueError("Viewer failed offline and size policy")
    _StaticAudit().verify(result)
    if shutil.which("node"):
        subprocess.run(["node", "--check", "-"], input=script, text=True, check=True)
    return result


if __name__ == "__main__":
    destination = ROOT.parent / "Isotherm-Demo.html"
    document = build()
    destination.write_bytes(document.encode())
    print(f"{destination.name} • {destination.stat().st_size:,} bytes • 7 read-only synthetic examples")
    print("SHA-256", hashlib.sha256(destination.read_bytes()).hexdigest())
