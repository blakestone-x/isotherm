import { $, num, esc, sci } from './ui.js';

export const chartMarkup = `
  <div class="plot-head flex">
    <h2>Conductance scan</h2>
    <div class="controls">
      <select id="channels" aria-label="Traces">
        <option value="both">Both channels</option>
        <option value="t">t channel</option>
        <option value="r">r channel</option>
      </select>
      <select id="range" aria-label="Energy window">
        <option value="focus">Transition</option>
        <option value="full">Full scan</option>
      </select>
    </div>
  </div>
  <div id="legend" class="legend"></div>
  <div id="plot" role="slider" aria-label="Sample along the energy axis. Use left or right arrow to inspect." tabindex="0"></div>
  <div id="cursor" class="cursor"></div>
  <p id="plot-note" class="muted"></p>`;

/** @typedef {[number,number,number,number|null,number|null]} Point */
/** @typedef {{plot:Point[],plot_lines:number[],width_demo?:object}} Trace */
/**
 * Draw with the actual energy coordinates. Plot lines refer to the original CSV.
 * Marker count is reduced independently of the raw path and cursor points.
 * @param {Trace} trace @param {number} errorAbs @param {Trace|null} other
 * @returns {() => void} ResizeObserver cleanup
 */
export function installChart(trace, errorAbs, other = null) {
  const host = $('plot'), rows = trace.plot;
  const channels = $('channels'), range = $('range');
  const same = rows.every(p => p[1] === p[2]);
  const nearest = (pts, target) => pts.reduce((best, p, i) =>
    Math.abs(p[0] - target) < Math.abs(pts[best][0] - target) ? i : best, 0);
  let index = nearest(rows, 0), first = 0, last = rows.length - 1;
  let drawCursor = () => {}, nearestX = () => 0;
  const fixed = x => x.toFixed(2);
  const line = (x1,y1,x2,y2,cls='grid') =>
    `<line class="${cls}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;
  const label = (x,y,text,align='middle',cls='tick') =>
    `<text class="${cls}" x="${x}" y="${y}" text-anchor="${align}">${esc(text)}</text>`;
  const path = (points, cls) => `<path d="M${points.join('L')}" class="${cls}"/>`;

  function render() {
    const w = Math.max(240, Math.floor(host.clientWidth));
    const small = w < 520, x0 = small ? 46 : 58, x1 = w - (small ? 11 : 19);
    const top = 22, base = small ? 178 : 229, rTop = base + 42, rBase = rTop + 61, height = rBase + 45;
    const focus = range.value === 'focus';
    const low = focus ? -4 : rows[0][0], high = focus ? 6 : rows[rows.length-1][0];
    const x = v => x0 + (v - low) / (high - low) * (x1 - x0);
    const y = v => base - v * (base - top);
    first = rows.findIndex(p => p[0] >= low);
    last = rows.findLastIndex(p => p[0] <= high);
    if (first < 0 || last < first) { range.value = 'full'; return render(); }
    const shown = rows.slice(first,last + 1);
    const active = channels.value === 'both' ? [1,2] : channels.value === 't' ? [1] : [2];
    const fit = shown.every(p => active.every(c => Number.isFinite(p[c+2])));
    const residual = (p,c) => p[c] - p[c+2];
    let rMax = Math.max(errorAbs || 0,1e-12);
    if (fit) for (const p of shown) for (const c of active) rMax = Math.max(rMax,Math.abs(residual(p,c)));
    const ry = v => (rBase + rTop) / 2 - v / rMax * 26;
    const xLabels = focus ? (small ? [-4,-2,0,2,4,6] : [-4,-3,-2,-1,0,1,2,3,4,5,6])
      : Array.from({length:5},(_,i)=>low+(high-low)*i/4);
    $('legend').innerHTML = [
      active.includes(1) ? '<span><i class="dot"></i>t · C,B → H,A</span>' : '',
      active.includes(2) ? '<span><i class="square"></i>r · H,A → C,B</span>' : '',
      fit ? '<span><i class="dash"></i>Broadened fit</span>' : '',
      same && active.length===2 ? '<span>Traces coincide</span>' : '',
      other ? '<span><i class="secondary"></i>Comparison</span>' : ''
    ].join('');
    const parts = [`<svg viewBox="0 0 ${w} ${height}" width="${w}" height="${height}" aria-hidden="true">
      <defs><clipPath id="chartClip"><rect x="${x0-2}" y="0" width="${x1-x0+4}" height="${base+8}"/></clipPath></defs>`];
    for (const mark of [0,.25,.5,.75,1]) parts.push(line(x0,y(mark),x1,y(mark)),label(x0-9,y(mark)+4,num(mark,2),'end'));
    parts.push(label(x0,11,'G / (e²/h)','start','axis'));
    for (const mark of xLabels) {
      const xx=x(mark);
      parts.push(line(xx,top,xx,base, mark===0?'origin':'grid'),line(xx,rTop,xx,rBase),
        label(xx,rBase+15,num(mark,focus?0:1),mark===high?'end':mark===low?'start':'middle'));
    }
    parts.push(label((x0+x1)/2,height-5,'Energy offset (µeV)','middle','axis'));
    if (fit) {
      const e = errorAbs || 0;
      parts.push(`<rect x="${x0}" y="${ry(e)}" width="${x1-x0}" height="${ry(-e)-ry(e)}" class="band"/>`,
        label(x0,rTop-9,'Raw − fit','start','axis'),label(x1,rTop-9,`Band ±${sci(e)}`,'end'),
        line(x0,ry(0),x1,ry(0),'origin'), label(x0-8,ry(0)+4,'0','end'),
        label(x0-8,ry(rMax)+4,rMax.toExponential(0),'end'),
        label(x0-8,ry(-rMax)+4,`−${rMax.toExponential(0)}`,'end'));
    } else parts.push(label((x0+x1)/2,ry(0),'No diagnostic fit available'));
    parts.push('<g clip-path="url(#chartClip)">');
    if (other?.plot?.length) for (const c of active)
      parts.push(path(other.plot.map(p=>`${fixed(x(p[0]))},${fixed(y(p[c]))}`),'compare-line'));
    for (const c of active) {
      const style = c===1 ? 't-trace' : 'r-trace';
      parts.push(path(shown.map(p => `${fixed(x(p[0]))},${fixed(y(p[c]))}`),style));
      if (fit) parts.push(path(shown.map(p => `${fixed(x(p[0]))},${fixed(y(p[c+2]))}`), 'fit-line'));
    }
    const stride = Math.max(1,Math.ceil(shown.length/(small?18:38)));
    for (const c of active) {
      for (let j=(c===1?0:Math.floor(stride/2));j<shown.length;j+=stride) {
        const xx=x(shown[j][0]), yy=y(shown[j][c]);
        parts.push(c===1 ? `<circle cx="${xx}" cy="${yy}" r="2.9" class="t-dot"/>` :
          `<rect x="${xx-2.3}" y="${yy-2.3}" width="4.6" height="4.6" class="r-dot"/>`);
      }
    }
    parts.push('</g>');
    if (fit) for (const c of active) parts.push(path(shown.map(p=>`${fixed(x(p[0]))},${fixed(ry(residual(p,c)))}`),c===1?'t-trace':'r-trace'));
    parts.push('<g id="hair"></g></svg>');
    host.innerHTML = parts.join('');
    host.setAttribute('aria-valuemin', String(first));
    host.setAttribute('aria-valuemax', String(last));
    $('plot-note').textContent = `${rows.length.toLocaleString('en-US')} plotted samples. ${fit?'The step fit checks shape. The band shows the declared absolute sample error. ':''}Use the pointer or arrow keys to inspect a row.`;
    nearestX = clientX => nearest(rows,low+(clientX-host.getBoundingClientRect().left-x0)/(x1-x0)*(high-low));
    drawCursor = i => {
      index = Math.max(first,Math.min(last,i));
      const p = rows[index], xx=x(p[0]);
      const entries = [`CSV ${trace.plot_lines?.[index] ?? '—'}`, `${num(p[0],4)} µeV`];
      $('hair').innerHTML = line(xx,top,xx,base,'cross')+line(xx,rTop,xx,rBase,'cross')+active.map(c=>{
        const key = c===1 ? 't' : 'r';
        entries.push(`${key} ${num(p[c],6)}`);
        if (fit) entries.push(`Δ${key} ${sci(residual(p,c))}`);
        return `<circle class="selected" cx="${xx}" cy="${y(p[c])}" r="4"/>`;
      }).join('');
      $('cursor').innerHTML = entries.map(s => `<span>${esc(s)}</span>`).join('');
      host.setAttribute('aria-valuenow', String(index));
      host.setAttribute('aria-valuetext', entries.join(', '));
    };
    drawCursor(index);
  }

  host.onpointermove = e => { if (e.pointerType !== 'touch') drawCursor(nearestX(e.clientX)); };
  host.onclick = e => drawCursor(nearestX(e.clientX));
  host.onkeydown = e => {
    const next = {ArrowLeft:index-1, ArrowRight:index+1, Home:first, End:last,
      PageDown:index-10, PageUp:index+10}[e.key];
    if (next !== undefined) { e.preventDefault(); drawCursor(next); }
  };
  channels.onchange = range.onchange = render;
  const observer = new ResizeObserver(render);
  observer.observe(host);
  render();
  return () => observer.disconnect();
}
