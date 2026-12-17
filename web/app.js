import { $, esc, num, sci, pct, interval, date, short, codeView, icon, badge } from './ui.js';
import { chartMarkup, installChart } from './chart.js';

/** @typedef {{id:string,name:string,sha256:string,report:{outcome:string,reason:string,next_test:string,lines:number[],rows:number,preview:number[][],error_abs:number,metadata:object,transform:object}}} Acquisition */
/** @typedef {{id:string,name:string,model:string,status:string,created:string,progress:number,digest:string,acquisition_id:string,exploratory:boolean,result:object|null,reviews:object[]}} Run */
/** @typedef {{projects:object[],pid:string,imports:Acquisition[],runs:Run[],run:Run|null,acq:Acquisition|null,blind:object|null,other:Run|null}} State */
/** @type {State} */
const s = { projects:[], pid:'', imports:[], runs:[], run:null, acq:null, blind:null, other:null };
const menu = {workbench:['chart','Workbench'],reviews:['inbox','Review inbox'],blind:['pilot','Blind pilot'],research:['lab','Diagnostics']};
const fixtures = {
  clean: ['Reference scan','Two equal steps · 0.30 µeV'],
  deceptive: ['Deceptive scan','A small plateau disturbance'],
  ambiguous: ['Ambiguous scan','Unverified electron temperature'],
  'asymmetric-a': ['Asymmetric A','t at 0.50 · r at 1.10 kBTc'],
  'asymmetric-b': ['Asymmetric B','t at 1.10 · r at 0.50 kBTc']
};
const cases = {
  'voltage-002':['Voltage · ρ = 0.002','One mode per port. The error limits grouped routing over the entire spectrum.'],
  'voltage-003':['Voltage · ρ = 0.003','Same inputs with a wider routing allowance. This is a group probability, distinct from single-port reflection.'],
  'equal-scan':['Identical scans','A translated logistic step and independent thermal broadening can exchange widths.'],
  harmonic:['Finite drive','Signed harmonics share a phase reference and a constant sinusoidal drive.'],
  flat:['Rank deficiency','A linear response can leave the drive amplitude unidentified even with multiple harmonics.'],
  conflict:['Harmonic conflict','A varying excitation challenges the constant-amplitude model.'],
  cycles:['Signed raw cycles','Two bounded-error synthetic traces. Estimate the sign of the first transport moment only.'],
  controls:['Stability checks','Sweep direction, thermal drift, common spectral shape and operating bias must remain consistent.']
};
const routes = () => Object.hasOwn(menu,location.hash.slice(1)) ? location.hash.slice(1) : 'workbench';
const project = () => s.projects.find(p=>p.id===s.pid);
const running = r => !!r && ['queued','running'].includes(r.status);
const nameOf = item => {
  if(Object.hasOwn(cases,item?.model)) return cases[item.model][0];
  if(Object.hasOwn(fixtures,item?.name)) return fixtures[item.name][0];
  return item?.name || 'Untitled scan';
};
const refRuns = () => s.runs.filter(r=>r.model==='reference' && r.status==='completed');
const latest = r => r?.reviews?.at(-1)?.decision || 'pending';
const path = id => encodeURIComponent(id);
const base = () => '/api/projects/'+path(s.pid);
const runPath = r => '/runs/'+path(r.id);
const btn = (action,label,ico='',cls='',extra='') => `<button type="button" data-action="${action}" class="${cls}" ${extra}>${ico?icon(ico):''}${esc(label)}</button>`;
const option = (val,name,active) => `<option value="${esc(val)}" ${active?'selected':''}>${esc(name)}</option>`;
const actions = (r) => r?.digest ? `<div class="controls">${btn('review','Review','inbox')}${btn('export','Export evidence','download','primary')}</div>` : '';
const stat = (key,value) => `<div><dt>${esc(key)}</dt><dd>${esc(value)}</dd></div>`;
const assumptions = a => Array.isArray(a) ? `<ul>${a.map(t=>`<li>${esc(t)}</li>`).join('')}</ul>` : '';
let cleanupChart = ()=>{}, poll, generation=0, previewBody=null;
const busy = new Set();

async function api(url, body, binary=false) {
  const res = await fetch(url.startsWith('/api/')?url:base()+url, {
    method:body?'POST':'GET', credentials:'same-origin', cache:'no-store',
    headers:{'X-Workbench':'1',...(body?{'Content-Type':'application/json'}:{})},
    body:body ? JSON.stringify(body) : undefined
  });
  if (!res.ok) {
    const detail = (await res.json().catch(()=>({})))?.detail;
    throw new Error(typeof detail==='string' ? detail : `Request failed (${res.status}). Check the input and refresh the session.`);
  }
  return binary?res.blob():res.json();
}
function notify(error){
  const target = $('dialog').open ? $('dialog-alert') : $('notice');
  target.innerHTML = error ? `<div class="problem">${icon('alert')}<span>${esc(error.message || error)}</span>${btn('dismiss','Dismiss','','plain')}</div>` : '';
}
function modal(title,html){
  const box = $('dialog');
  box.innerHTML = `<div class="flex"><h2 id="dialog-title">${esc(title)}</h2>${btn('close','','close','bare','aria-label="Close dialog"')}</div><div id="dialog-alert" role="alert"></div>${html}`;
  if (!box.open) box.showModal();
}
$('dialog').onclose = ()=>{previewBody = null; $('dialog').replaceChildren();};
function route(page){
  if (routes()!==page) history.pushState(null,'','#'+page);
  render(); $('main').focus(); window.scrollTo(0,0);
}
window.onhashchange = ()=>{
  if(routes()==='workbench'&&!s.acq&&s.imports.length) {
    const acquisition=s.runs.find(r=>r.acquisition_id)?.acquisition_id || s.imports[0].id;
    Promise.resolve(selectAcquisition(acquisition)).catch(notify);
  } else render();
  $('main').focus();
};

async function catalog(){
  const pid = s.pid;
  const [imports,runs,blind] = await Promise.all([api('/imports'),api('/runs'),api('/blind')]);
  if (s.pid===pid) Object.assign(s,{imports,runs,blind});
}
async function selectRun(id, go=true){
  const token = ++generation;
  clearTimeout(poll);
  const r = await api('/runs/'+path(id));
  if(token!==generation) return;
  s.run = r; s.acq = s.imports.find(a=>a.id===r.acquisition_id); s.other = null;
  if (go) route(['reference','intake'].includes(r.model)?'workbench':'research'); else render();
  schedule();
}
function schedule(){
  clearTimeout(poll);
  if (!s.runs.some(running) && !running(s.run)) return;
  const token=generation;
  poll = setTimeout(async()=>{
    try {
      const wasRunning = running(s.run);
      const runs = await api('/runs');
      if(token!==generation) return;
      const active = wasRunning ? await api(runPath(s.run)) : null;
      if(token!==generation) return;
      s.runs=runs;
      if(active) s.run=active;
      if (active && routes()===(['reference','intake'].includes(active.model)?'workbench':'research')) {
        if(!running(active)) render();
        else if($('progress')) {
          $('progress').value=active.progress;
          $('progress-text').textContent=`${active.status} · ${active.progress}%`;
        }
      } else if (routes()==='reviews' && !$('review-note')?.value && !document.querySelector('#review-note:focus')) render();
      schedule();
    }catch(err){notify(err);}
  },650);
}
async function start(model, acq=null){
  const pid=s.pid;
  const r = await api('/runs',acq ? {model,acquisition_id:acq.id} : {model});
  if(pid!==s.pid) return;
  await catalog();
  if(pid===s.pid) await selectRun(r.id);
}
async function openProject(pid, bootstrap=false){
  clearTimeout(poll);
  const token = ++generation;
  cleanupChart();
  Object.assign(s,{pid,imports:[],runs:[],acq:null,run:null,other:null,blind:null});
  $('main').innerHTML = '<p role="status">Reading project…</p>';
  $('bar').replaceChildren();
  await catalog();
  if(token!==generation)return;
  if (bootstrap && !s.runs.length && !s.imports.length && project()?.name==='Transport controls'){
    let acq;
    try { acq=await api('/imports',{fixture:'clean'}); }
    catch(error){ render(); notify(error); return; }
    if (acq.report.outcome==='ready') {
      try { return await start('reference',acq); }
      catch(error){ await catalog(); s.acq=acq; render(); notify(error); return; }
    }
    await catalog();
  }
  const r = s.runs.find(r=>r.model==='reference') || s.runs[0];
  if(r) await selectRun(r.id,false);
  else {s.acq = s.imports[0];render();}
  if(!bootstrap&&pid===s.pid)route('workbench');
}

function shell(){
  const nav=routes();
  const count=s.runs.filter(r=>r.digest && !r.reviews?.length).length;
  $('nav').innerHTML=Object.entries(menu).map(([key,[ico,title]])=>`<a href="#${key}" ${nav===key?'aria-current="page"':''}>${icon(ico)}${title}${key==='reviews' && count?`<span>${count}</span>`:''}</a>`).join('');
  $('bar').innerHTML=`<div class="shell flex">
    <div class="controls project">${icon('folder')}<select aria-label="Current project" id="project">${s.projects.map(p=>option(p.id,p.name,p.id===s.pid)).join('')}</select>
    ${btn('new','New project','plus','plain')}</div>
    <div class="controls">${btn('examples','Examples','book','plain')}${btn('import','Import scan','upload')}</div>
  </div>`;
}
function render(){
  if (!s.pid) return;
  cleanupChart(); cleanupChart=()=>{};
  shell();
  const page = routes();
  document.title = menu[page][1]+' · Isotherm';
  $('main').innerHTML = ({workbench,reviews,blind,research})[page]();
  if(page==='workbench' && s.run?.model==='reference' && s.run?.result?.plot?.length)
    cleanupChart=installChart(s.run.result,s.acq?.report?.error_abs,s.other?.result);
}
function heading(title,subtitle,buttons=''){
  return `<div class="heading flex"><div><h1>${esc(title)}</h1><div class="sub">${subtitle}</div></div>${buttons}</div>`;
}
function job(r){
  if (!r) return '';
  const retry = r.model==='reference' ? btn('analyze','Retry','play') : '';
  return `<section class="panel job"><h2>${esc(nameOf(r))}</h2>
    ${running(r)?`<p id="progress-text" role="status">${esc(r.status)} · ${num(r.progress,0)}%</p>
      <progress id="progress" max="100" value="${num(r.progress,0)}"></progress>${btn('cancel','Cancel job','close')}`
      :`${badge(r.status)}<p>${esc(r.error || 'This job has no result.')}</p>${retry}`}</section>`;
}
function sampleTable(rows){
  if(!rows?.length)return '';
  const context = rows[0].length===4;
  return `<div class="scroll"><table><thead><tr>${context?'<th>CSV line</th>':''}<th>Offset · µeV</th><th>t · e²/h</th><th>r · e²/h</th></tr></thead><tbody>${rows.map(row=>`<tr>${row.map((x,i)=>`<td>${context&&i===0?esc(x):(Math.abs(x)<1e-6&&x!==0?sci(x):num(x,7))}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

function preview(a){
  const p=a.report, ok=p.outcome==='ready';
  return `<div class="notice ${ok?'pass':'hold'}">
    <div class="flex"><strong>${ok?'Eligible for reference replay':'Analysis blocked'}</strong>${badge(p.outcome)}</div>
    <p>${esc(p.reason)}</p>${ok?'':`<p><b>Affected</b> · ${p.lines?.length?'CSV '+esc(p.lines.join(', ')):esc(p.affected||'whole scan')}</p><p><b>Next test</b> · ${esc(p.next_test)}</p>`}</div>
    <p class="muted">${esc(p.rows?.toLocaleString('en-US'))} rows read · ${esc(p.metadata?.instrument_id || 'No verified instrument')} · ${esc(p.metadata?.calibration_id || 'No verified calibration')}</p>
    ${p.local_samples?.length?`<h3>Samples near the finding</h3>${sampleTable(p.local_samples.map(q=>[q.line,...q.values]))}`:
      p.preview?.length?`<h3>First rows</h3>${sampleTable(p.preview)}`:''}
    ${codeView('Acquisition record',p.metadata)}${codeView('Transformation and hashes',p.transform)}`;
}

function intakeControls(a){
  if(!a)return '';
  const ready=a.report.outcome==='ready';
  return `<div class="panel">
    <h2>Model selection</h2>
    <label>Observation model<select id="model" ${ready?'':'disabled'}><option value="reference">Reference v1 · zero drive</option></select></label>
    <p>One external mode per lead. Translate the fixed filter at 8 mK and solve for two floating islands at a normalized bias of 1.28. Reservoirs are 16 and 32 mK.</p>
    <p class="muted">The heat loss law is illustrative. Only eligible scans can enter this solver. Other observation models are separate <a href="#research">diagnostics</a>.</p>
    ${ready ? btn('analyze',s.blind?.phase==='sealed'?'Run analysis':'Run exploratory analysis','play','primary') : btn('import','Import a corrected version','upload')+btn('intake','Prepare rejection report','book')}
    </div>`;
}
function picker(){
  return `<div class="controls picker">
    <label>Acquisition<select id="scan">${option('','Select scan',!s.acq)}${s.imports.map(a=>option(a.id,nameOf(a)+' · '+short(a.id),s.acq?.id===a.id)).join('')}</select></label>
    ${s.run?.model==='reference' && s.run.digest?`<label>Compare<select id="compare">${option('','Choose a run',!s.other)}${refRuns().filter(r=>r.id!==s.run.id).map(r=>option(r.id,nameOf(r)+' · '+short(r.id),s.other?.id===r.id)).join('')}</select></label>`:''}
  </div>`;
}
function comparison(){
  if(!s.other)return '';
  return `<section class="panel comparison"><div class="flex"><h2>Run comparison</h2>${btn('clear','Remove','close','plain')}</div><div class="scroll">
    <table><thead><tr><th>Scan</th><th>Finding</th><th>Gain</th><th>Power · aW</th><th>Maximum residual</th></tr></thead><tbody>
    ${[s.run,s.other].map(r=>`<tr><td>${esc(nameOf(r))} · ${esc(short(r.id))}</td><td>${badge(r.result.outcome)}</td><td>${pct(r.result.gain_pct)}</td><td>${num(r.result.power_aw)}</td><td>${sci(r.result.residual)}</td></tr>`).join('')}</tbody></table></div></section>`;
}
function audit(r){
  return `<section class="panel audit"><div class="flex"><h2>Evidence trail</h2>${actions(r)}</div>
    <p class="hash">Run ${esc(r.id)}<br>Result ${esc(r.digest)}</p>
    ${s.acq?`<details><summary>Intake and raw sample preview</summary>${preview(s.acq)}</details>`:''}
    ${codeView('Version, input hashes and policy',r.spec)}${codeView('Sample influence on power',r.result?.influence)}
    ${codeView('Review history',r.reviews)}${codeView('Source hashes',r.result?.source_hashes)}
  </section>`;
}

function heatLoss(y){
  const check = y.leakage_sensitivity;
  if(!check?.cases?.length)return '';
  const lines=check.cases.map(c=>{
    const label=c.multiplier===1?'1× · reference':num(c.multiplier,1)+'×';
    const result=c.accepted?c.direction:'unresolved';
    return `<tr><th scope="row">${label}</th><td>${pct(c.gain_pct)}</td><td>${interval(c.sensitivity_pct,3)}</td><td>${esc(result)}</td></tr>`;
  }).join('');
  return `<section class="panel losses" aria-labelledby="loss-title">
    <h2 id="loss-title">How heat loss changes the result</h2>
    <p>Multiply the assumed heat-loss coefficient at both islands. Each row solves again for both temperatures and potentials.</p>
    <div class="scroll" tabindex="0" role="region" aria-label="Heat-loss comparison">
      <table><thead><tr><th scope="col">Loss factor</th><th scope="col">Gain</th><th scope="col">Refit range</th><th scope="col">vs. reference</th></tr></thead>
      <tbody>${lines}</tbody></table>
    </div>
    <p><strong>Across these assumptions · ${esc(check.direction)}</strong></p>
    <p class="muted">Each gain compares modeled power with the same elastic limit. The refits are selected stress tests. No statistical coverage is implied.</p>
    ${codeView('Rebalanced states, heat budgets and checks',check)}
  </section>`;
}
function finding(r){
  const y=r.result, yes=y.outcome==='model-supported';
  const value=y.interval_pct ? interval(y.interval_pct) : pct(y.gain_pct);
  return `<aside class="panel finding">
    <div class="flex"><h2>${y.leakage_sensitivity?'Fixed model':'Decision'}</h2>${badge(y.outcome)}</div>
    ${value!=='—' ? `<div class="gain ${y.interval_pct?'wide':''} ${yes?'':'caution'}">${value}</div><div class="muted">${y.interval_pct?'Conditional gain range':'Modeled power gain'} vs. elastic reference</div>` : ''}
    ${yes?'':'<p class="caution"><strong>Abstain from a device decision</strong></p>'}
    <p>${esc(y.reason)}</p>
    ${Number.isFinite(y.power_aw)?`<dl class="metrics">${stat('Power',num(y.power_aw,4)+' aW')}${stat('Elastic limit',num(y.ledger?.benchmark_aw,4)+' aW')}
      ${stat('Current',num(y.ledger?.current_pa,4)+' pA')}${stat('Applied bias',num(y.ledger?.bias_uv,4)+' µV')}</dl>`:''}
    ${y.sensitivity_pct?`<div class="stress"><span>Refit sensitivities</span><strong>${interval(y.sensitivity_pct)}</strong><small>Selected perturbations only. No confidence level.</small></div>`:''}
    ${y.leakage_sensitivity?.direction==='inconclusive'?`<div class="warning"><strong>${icon('alert',16)} Heat-loss sensitivity is inconclusive</strong>
      <p>${y.leakage_sensitivity.sign_reversal?'Changing the assumed losses reverses the central estimate.':'The tested cases do not resolve the sign.'} Withhold a device decision until the losses are measured.</p></div>`:''}
    ${y.width_demo?`<div class="warning"><strong>${icon('alert',16)} Width can reverse the sign</strong>
      <p>Using the broadened 10–90% width of ${num(y.width_demo.observed_10_90_uev)} µeV as intrinsic predicts <b>${pct(y.width_demo.naive_gain_pct,2)}</b>.</p></div>`:''}
    ${y.affected?`<p><b>Affected</b> · ${esc(y.affected)}</p>`:!yes&&y.affected_lines?`<p>Affected CSV lines ${esc(y.affected_lines.join('–'))}</p>`:''}
    <h3>Next measurement</h3><p>${esc(y.next_test)}</p></aside>`;
}
function workbench(){
  const a=s.acq, r=['reference','intake'].includes(s.run?.model)?s.run:null, y=r?.result;
  if(!s.imports.length)return heading('Calibration workbench','Local synthetic scans only')+
    `<section class="panel empty">${icon('chart',44)}<h2>Start with a scan</h2><p>Inspect a synthetic example or choose a CSV and its calibration manifest.</p><div class="controls">${btn('examples','Browse examples','book','primary')}${btn('import','Import scan','upload')}</div></section>`;
  const top=heading(a?nameOf(a):'Calibration workbench',a?`${esc(a.report.rows?.toLocaleString('en-US'))} samples · ${esc(a.report.metadata?.device_id)} · ${r?.model==='reference'?'Reference v1 · 8 / 16 / 32 mK':'Intake'}`:'Select an acquisition to inspect',actions(r));
  const bar=`<div class="flex toolbar">${picker()}${r?`<div class="controls statuses">${r.exploratory?'<b>Exploratory</b>':''}${badge(r.status)}<span>Review · ${esc(latest(r))}</span></div>`:''}</div>`;
  if (!a)return top+bar;
  if (!r)return top+bar+`<div class="split"><section class="panel"><h2>Scan inspection</h2>${preview(a)}</section>${intakeControls(a)}</div>`;
  if(!y)return top+bar+job(r);
  if(r.model==='intake') return top+bar+`<div class="split"><section class="panel"><h2>Intake only</h2>${preview(a)}</section>${finding(r)}</div>${audit(r)}`;
  return top+bar+comparison()+`<div class="split">
    <div class="stack"><section class="panel plot">${y.plot?.length?chartMarkup:'Plot unavailable'}</section>
    ${heatLoss(y)}
    <section class="panel">
      <h2>Numerical checks</h2>
      <dl class="metrics four">${stat('Solver residual',sci(y.residual))}${stat('Condition number',num(y.condition,2))}${stat('Grid difference',sci(y.numerical?.grid_max_delta))}${stat('Jacobian error',sci(y.numerical?.jacobian_max_error))}</dl>
      <p>Normalized power <b>${num(y.power,7)}</b> · Hot heat <b>${num(y.heat,7)}</b> · k<sub>B</sub>²T<sub>C</sub>²/h</p>
      <p class="muted">Local roots only. Global uniqueness remains open.</p>
      ${codeView('Quadrature and convergence',y.numerical)}${codeView('All candidate states',{order:y.state_order,candidates:y.candidates})}
      ${codeView('Current and heat balance',y.ledger)}${codeView('Sensitivity refits',{uncertainties:y.uncertainties,refits:y.refits})}
      ${codeView('Fitted step diagnostics',y.overlay)}
    </section></div>
    <div class="stack">${finding(r)}<section class="panel"><h2>Model limits</h2>${assumptions(y.assumptions)}
      ${btn('analyze',s.blind?.phase==='sealed'?'Replay reference':'Run exploratory replay','undo')}
    </section></div></div>${audit(r)}`;
}

function reviews(){
  const r=s.run,y=r?.result;
  const body = s.runs.map(row=>`<tr class="${row.id===r?.id?'chosen':''}">
    <td><button class="plain" data-action="open" data-id="${esc(row.id)}">${esc(nameOf(row))}${icon('right',14)}</button><small>${date(row.created)} · ${esc(short(row.id))} ${row.exploratory?'· Exploratory':''}</small></td>
    <td>${badge(row.status)}</td><td>${row.result?badge(row.result.outcome):'—'}</td>
    <td>${row.result?esc(latest(row)):'—'}</td><td>${row.digest?btn('choose','Inspect','','',`data-id="${esc(row.id)}"`):''}</td></tr>`).join('');
  return heading('Review inbox','Local role simulation · approval applies to a single result digest',btn('refresh','Refresh','undo'))+
    `<section class="panel scroll"><table><thead><tr><th>Run</th><th>Processing</th><th>Scientific support</th><th>Review</th><th>Action</th></tr></thead>
      <tbody>${body || '<tr><td colspan="5">No runs in this project yet.</td></tr>'}</tbody></table></section>`+
    (y?`<div class="split" id="review-section"><section class="panel">
      <div class="flex"><h2>${esc(nameOf(r))}</h2>${btn('export','Export evidence','download')}</div>
      <p class="hash">${esc(r.digest)}</p><p>Simulated review only. Reproduce the result, inspect the source assumptions and record objections before accepting any inference.</p>
      <label>Review note<textarea id="review-note" rows="3" maxlength="1000" required placeholder="Evidence checked, limits and reasons for this decision"></textarea></label>
      <div class="controls">${btn('reject','Reject','close')}${btn('approve','Approve simulation','check','primary',y.outcome==='model-supported'?'':'disabled')}</div>
      ${y.outcome==='model-supported'?'':'<p class="muted">Only a model-supported inference is eligible for approval.</p>'}
      <h3>Review log</h3>${r.reviews?.map(item=>`<article>${badge(item.decision)} ${esc(item.reviewer)} · ${date(item.created)}<p>${esc(item.note)}</p></article>`).join('')||'<p>No review yet.</p>'}
    </section>${finding(r)}</div>`:'');
}
function blind(){
  const b=s.blind;
  if(!b)return '<p>Loading the sealed record…</p>';
  const sealed=b.phase==='sealed', committed=b.phase==='committed', seen=b.phase==='revealed';
  const ready=refRuns().filter(r=>!r.exploratory);
  return heading('Blind pilot','One prediction per project · independent custody is simulated',btn('refresh','Refresh','undo'))+
  `<div class="split"><section class="panel trial">
    <div class="flex"><h2>Prediction record</h2>${badge(b.phase)}</div>
    <p>The hidden value is random synthetic data. This exercise tests event order and evidence integrity only. Use the separate custody procedure in docs/PILOT.md for a retrospective evaluation.</p>
    <h3>01 · Sealed observation</h3><p class="hash">${esc(b.commitment)}</p>
    <h3>02 · Commit a prediction</h3>
    ${sealed?ready.length?`<label>Primary replay<select id="primary">${ready.map(r=>option(r.id,`${nameOf(r)} · ${short(r.id)} · ${r.result.outcome==='model-supported'?num(r.result.power_aw,4)+' aW':'abstain'}`,r.id===s.run?.id)).join('')}</select></label>
      <p>This freezes the chosen result. All later submissions are exploratory.</p>${btn('commit','Commit prediction','pilot','primary',b.verified?'':'disabled')}`:'<p>Complete a reference replay first.</p>':
      `<p>${esc(b.prediction?.decision)} · ${num(b.prediction?.power_aw,4)} aW</p><p class="hash">${esc(b.prediction?.digest)}</p>`}
    <h3>03 · Unblind</h3>
    ${seen?`<p>Observed power <b>${num(b.observation?.power_aw,4)} ± ${num(b.observation?.error_aw,4)} aW</b></p>${codeView('Pilot score',b.score)}`:committed?
      `<p>Save the prediction receipt before revealing the observation. This action cannot be undone.</p>${btn('reveal','Reveal observation','right','primary',b.verified?'':'disabled')}`:'<p>The observation stays hidden until commitment.</p>'}
    </section><aside class="panel"><h2>Signed receipts</h2><p>${b.verified?'Signature chain verified locally.':'Verification failed. Stop the trial.'}</p>
    ${b.receipts?.map((v,i)=>`<h3>${['Seal','Prediction','Reviewer','Reveal'][i]||'Event'}</h3><p class="hash">${esc(v)}</p>`).join('')||''}
    <p class="muted">Keep a copy of the receipt outside the application to detect history changes. Local signatures do not prove a trusted wall-clock time.</p>${codeView('Public trial record',b)}
    </aside></div>`;
}

function research(){
  const r=Object.hasOwn(cases,s.run?.model)?s.run:null, y=r?.result;
  return heading('Research diagnostics','Opt-in synthetic checks · separate observation models',actions(r))+
    `<div class="split"><section class="panel">
      <h2>Choose a diagnostic</h2><p>Each check uses its own archived inputs. No case changes or calibrates your selected scan.</p>
      ${Object.entries(cases).map(([key,[label,about]])=>`<article class="flex"><div><h3>${label}</h3><p>${about}</p></div>
      ${btn('diagnostic','Run','play','',`data-model="${key}" aria-label="Run ${label}"`)}</article>`).join('')}</section>
      <div class="stack">${y?`<section class="panel"><h2>${esc(nameOf(r))}</h2><p>${esc(y.scope)}</p>
        ${badge(r.status)} ${r.exploratory?'Exploratory · ':''}Review · ${esc(latest(r))}</section>${finding(r)}
        <section class="panel"><h2>Assumptions</h2>${assumptions(y.assumptions)}${codeView('Computed results',y.details)}${codeView('Numerical policy',y.policy)}</section>`
        :r?job(r):`<aside class="panel"><h2>Interpretation</h2><p>Start with both voltage cases to see how a small increase in allowed routing error changes the decision.</p><p>Harmonic checks require signed, phase-referenced traces. Finite-drive results cannot enter the zero-drive replay.</p></aside>`}</div></div>${y?audit(r):''}`;
}

function showExamples(){
  modal('Synthetic examples',`<p>Inspect the input and its calibration record before adding it to this project.</p>
    ${Object.entries(fixtures).map(([key,[label,desc]])=>`<article class="flex"><div><strong>${label}</strong><p>${desc}</p></div>
       ${btn('fixture','Preview','right','',`data-fixture="${key}" aria-label="Preview ${label}"`)}</article>`).join('')}`);
}
function upload(){
  modal('Import scan',`<p>Choose a synthetic CSV and its matching thermal-scan/2 JSON manifest. Keep real measurements out of this demo.</p>
    <div class="notice"><code>offset_uev,t_norm,r_norm</code><p>Energy offset in µeV relative to the crossing. Both conductances use e²/h. Channel t carries C,B → H,A. Channel r carries H,A → C,B.</p>
    <p>Raw gate volts require calibrated conversion before import. Preserve the original bytes and document any correction in a new manifest.</p></div>
    <label>Scan CSV · up to 96 MiB<input type="file" id="csv" accept=".csv"></label>
    <label>Calibration JSON · up to 32 KiB<input type="file" id="metadata" accept=".json"></label>
    ${btn('preview','Preview import','right','primary')}<div id="preview"></div>`);
}
async function inspect(body,title){
  const a=await api('/preview',body);
  if(!$('dialog').open)return;
  const ready=a.report.outcome==='ready';
  const canSave=a.report.metadata?.source==='synthetic' && (ready || ['thermal_slope','temperature_ambiguity'].includes(a.report.code));
  previewBody=canSave?body:null;
  modal(title,`${preview(a)}<p class="hash">CSV SHA-256 · ${esc(a.sha256)}</p>
    <div class="controls">${body.fixture?btn('examples','All examples'):btn('import','Choose files')}
      ${canSave?btn('save',ready?'Import scan':'Save blocked record','plus','primary'):''}</div>`);
}
function base64(file,limit){
  if(!file || !file.size || file.size>limit) throw new Error('Choose both files and check the size limits.');
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result).split(',')[1]);
    reader.onerror=()=>reject(new Error('Unable to read this file. Choose a readable local copy.'));
    reader.readAsDataURL(file);
  });
}
async function save(){
  if(!previewBody)throw new Error('Preview the files again.');
  const a=await api('/imports',previewBody);
  await catalog();
  $('dialog').close();
  selectAcquisition(a.id,true);
}
function selectAcquisition(id,forcePreview=false){
  const r=s.runs.find(row=>row.acquisition_id===id);
  if (r&&!forcePreview) return selectRun(r.id);
  ++generation;
  s.run=null; s.other=null; s.acq=s.imports.find(a=>a.id===id);
  route('workbench'); schedule();
}

async function refresh(){
  await catalog();
  if(s.run)await selectRun(s.run.id,false);
  else render();
}
async function decide(decision){
  const note=$('review-note').value.trim(), r=s.run;
  if (!note){$('review-note').focus();throw new Error('Record what you checked and why.');}
  if (!r?.digest || (decision==='approve' && r.result.outcome!=='model-supported'))
    throw new Error('This result is ineligible for approval.');
  await api(runPath(r)+'/reviews',{digest:r.digest,decision,note});
  await refresh();
  $('review-section')?.scrollIntoView();
}
async function download(){
  const r=s.run;
  const blob=await api(runPath(r)+'/export',{},true);
  const link=document.createElement('a');
  link.download='Isotherm-'+short(r.id)+'.zip';
  link.href=URL.createObjectURL(blob);
  document.body.appendChild(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}

const commands={
  dismiss:()=>notify(null),
  close:()=>$('dialog').close(),
  examples:showExamples,
  import:upload,
  fixture:el=>inspect({fixture:el.dataset.fixture},fixtures[el.dataset.fixture][0]),
  preview:async()=>{
    const [csv_b64,metadata_b64]=await Promise.all([base64($('csv').files[0],96*1024**2),base64($('metadata').files[0],32768)]);
    await inspect({csv_b64,metadata_b64},'Import preview');
  },
  save,
  new:()=>modal('New project',`<label>Project name<input id="name" type="text" required maxlength="64" autofocus></label>
    <p>Keep identifiers anonymous. Each project receives its own synthetic holdout.</p>${btn('create','Create project','plus','primary')}`),
  create:async()=>{
    const name=$('name').value.trim();
    if(!name)throw new Error('Enter a project name.');
    const p=await api('/api/projects',{name});
    s.projects=await api('/api/projects');
    $('dialog').close();
    await openProject(p.id);
  },
  intake:()=>start('intake',s.acq),
  analyze:()=>{
    if(s.acq?.report?.outcome!=='ready')throw new Error('This scan is blocked. Correct the flagged input.');
    return start('reference',s.acq);
  },
  diagnostic:el=>start(el.dataset.model),
  cancel:async()=>{await api(runPath(s.run)+'/cancel',{});await refresh();},
  review:()=>{route('reviews');$('review-section')?.scrollIntoView();},
  export:download,
  refresh,
  clear:()=>{s.other=null;render();},
  open:el=>selectRun(el.dataset.id),
  choose:async el=>{await selectRun(el.dataset.id,false);$('review-section')?.scrollIntoView();},
  approve:()=>decide('approve'),
  reject:()=>decide('reject'),
  commit:async()=>{
    const r=refRuns().find(r=>r.id===$('primary').value);
    if(!r || r.exploratory) throw new Error('Select a primary reference run.');
    const pid=s.pid;
    const result=await api('/blind/commit',{run_id:r.id,digest:r.digest});
    if(pid===s.pid){s.blind=result;render();}
  },
  reveal:async()=>{
    const pid=s.pid;
    const result=await api('/blind/reveal',{});
    if(pid===s.pid){s.blind=result;render();}
  }
};
document.addEventListener('click',async event=>{
  const el=event.target.closest('button[data-action]');
  if(!el || el.disabled)return;
  const action=el.dataset.action;
  if (busy.has(action))return;
  busy.add(action); el.disabled=true; el.setAttribute('aria-busy','true');
  try{notify(null);await commands[action](el);}
  catch(err){notify(err);}
  finally{busy.delete(action);el.disabled=false;el.removeAttribute('aria-busy');}
});
document.addEventListener('change',async event=>{
  const {id,value}=event.target;
  try{
    if(id==='project')await openProject(value);
    if(id==='scan')await selectAcquisition(value);
    if(id==='compare'){
      const token=generation;
      const other=value?await api('/runs/'+path(value)):null;
      if(token===generation&&$('compare')?.value===value){s.other=other;render();}
    }
  }catch(err){notify(err);}
});
document.addEventListener('keydown',e=>{
  if(e.key==='Enter' && e.target.id==='name')$('dialog').querySelector('[data-action="create"]').click();
});
async function boot(){
  s.projects=await api('/api/projects');
  if(!s.projects.length)throw new Error('No local demo project is available.');
  await openProject(s.projects[0].id,true);
}
boot().catch(err=>{$('main').textContent='Could not load local data. Refresh this page after checking the service.';notify(err);});
