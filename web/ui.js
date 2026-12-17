/** All text and attributes that originate in the catalog must be escaped. */
export const esc = (value) => String(value ?? '').replace(/[&<>"']/gu, c => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[c]);
export const $ = (id) => document.getElementById(id);
export const num = (value, digits = 3) => Number.isFinite(value)
  ? value.toFixed(digits).replace(/^-/, '−') : '—';
export const pct = (value, digits = 3) => Number.isFinite(value)
  ? (value > 0 ? '+' : '') + num(value, digits) + '%' : '—';
export const interval = (pair, digits = 2) => pair?.map(v => pct(v, digits)).join(' to ') ?? '—';
export const sci = (value) => Number.isFinite(value) ? value.toExponential(2) : '—';
export const short = value => String(value || '').slice(0, 10);
export const date = value => {
  const dt = new Date(value);
  return value && Number.isFinite(dt.getTime()) ? dt.toISOString().slice(0,16).replace('T',' ') + ' UTC' : '—';
};
export const codeView = (title, obj) => obj === undefined ? '' :
  `<details><summary>${esc(title)}</summary><pre>${esc(JSON.stringify(obj, null, 2))}</pre></details>`;
const paths = {
  plus: 'M12 5v14M5 12h14',
  down: 'M6 9l6 6 6-6',
  right: 'M5 12h14m-6-6 6 6-6 6',
  close: 'M6 6l12 12M18 6 6 18',
  upload: 'M12 16V3m-5 5 5-5 5 5M4 14v6h16v-6',
  download: 'M12 3v13m-5-5 5 5 5-5M4 15v5h16v-5',
  play: 'M7 4v16l13-8z',
  folder: 'M3 6a1 1 0 0 1 1-1h6l2 2h8a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z',
  check: 'M4 12l5 5L20 6',
  alert: 'M12 3 2 20h20L12 3Zm0 6v4m0 3v.2',
  inbox: 'M4 4h16v16H4zM8 9h8M8 14l2 2 5-5',
  chart: 'M3 3v18h18M6 16C16 16 9 6 21 6',
  pilot: 'M6 10h12v11H6zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3',
  lab: 'M8 3h8M10 3v7L3 20q0 1 1 1h16q1 0 1-1L14 10V3M7 15h10',
  compare: 'M5 8h15l-4-4M19 16H4l4 4',
  book: 'M5 4h14v16H5zM9 8h6M9 12h6M9 16h4',
  info: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.4',
  undo: 'M4 4v6h6M4 10a8 8 0 1 1 2 8'
};
export const icon = (name, size = 17) =>
  `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
export const badge = (value) => {
  const ok = ['model-supported','ready','approve','complete','completed','succeeded'].includes(value);
  const warn = ['unsupported','inconclusive','failed','reject','invalid','cancelled'].includes(value);
  return `<span class="badge ${ok ? 'ok' : warn ? 'warn' : ''}">${ok ? icon('check',14) : warn ? icon('alert',14) : ''}${esc(value || 'pending')}</span>`;
};
