import { geoMercator, geoPath } from 'd3';
import { feature } from 'topojson-client';
import { h, getJSON, townKey } from './util.js';

const NS = 'http://www.w3.org/2000/svg';
const s = (tag, attrs = {}, ...kids) => {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
};

function tipFor(host) {
  const tip = h('div', { class: 'tip', role: 'presentation' });
  host.append(tip);
  return {
    show(x, y, title, rows) {
      tip.replaceChildren(h('b', { text: title }), ...rows.map((r) => h('div', {}, r.color ? h('span', { class: 'dot', style: `background:${r.color}` }) : null, r.text)));
      tip.style.display = 'block';
      const w = host.clientWidth;
      tip.style.left = `${Math.min(Math.max(x + 14, 0), w - tip.offsetWidth - 4)}px`;
      tip.style.top = `${Math.max(y - tip.offsetHeight - 10, 0)}px`;
    },
    hide() { tip.style.display = 'none'; },
  };
}

// 折線圖：xs 為年份，series 內 values 可含 null
export function lineChart(host, { xs, series, unit = '%', yMin = 0, yMax }) {
  const W = 760, H = 320, m = { l: 44, r: 16, t: 12, b: 28 };
  const all = series.flatMap((x) => x.values.filter((v) => v != null));
  const hi = yMax ?? Math.ceil(Math.max(...all) / 10) * 10;
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const X = (v) => m.l + ((v - x0) / (x1 - x0 || 1)) * (W - m.l - m.r);
  const Y = (v) => H - m.b - ((v - yMin) / (hi - yMin)) * (H - m.t - m.b);
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': '趨勢折線圖，完整數字見下方資料表' });
  for (let v = yMin; v <= hi; v += 10) {
    svg.append(s('line', { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: '#ece4d3', 'stroke-width': 1 }));
    svg.append(s('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end' }, `${v}${unit}`));
  }
  for (const v of xs) svg.append(s('text', { x: X(v), y: H - 8, 'text-anchor': 'middle' }, v));
  for (const se of series) {
    const pts = xs.map((x, i) => [x, se.values[i]]).filter((p) => p[1] != null);
    svg.append(s('polyline', { points: pts.map((p) => `${X(p[0])},${Y(p[1])}`).join(' '), fill: 'none', stroke: se.color, 'stroke-width': 2, 'stroke-linejoin': 'round' }));
    for (const p of pts) svg.append(s('circle', { cx: X(p[0]), cy: Y(p[1]), r: 4.5, fill: se.color, stroke: '#fffdf8', 'stroke-width': 2 }));
  }
  const cross = s('line', { y1: m.t, y2: H - m.b, stroke: '#665f54', 'stroke-width': 1, 'stroke-dasharray': '3 3', visibility: 'hidden' });
  svg.append(cross);
  const wrap = h('div', { class: 'chart' }, svg);
  host.replaceChildren(wrap);
  const tip = tipFor(wrap);
  const hit = s('rect', { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: 'transparent' });
  svg.append(hit);
  hit.addEventListener('pointermove', (e) => {
    const r = svg.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    let best = 0;
    xs.forEach((x, i) => { if (Math.abs(X(x) - px) < Math.abs(X(xs[best]) - px)) best = i; });
    cross.setAttribute('x1', X(xs[best])); cross.setAttribute('x2', X(xs[best])); cross.setAttribute('visibility', 'visible');
    tip.show((X(xs[best]) / W) * r.width, e.clientY - r.top, String(xs[best]),
      series.filter((se) => se.values[best] != null).sort((a, b) => b.values[best] - a.values[best])
        .map((se) => ({ color: se.color, text: `${se.name} ${se.values[best].toFixed(1)}${unit}` })));
  });
  hit.addEventListener('pointerleave', () => { tip.hide(); cross.setAttribute('visibility', 'hidden'); });
}

// 地圖：fillFn(county, town) -> {fill, opacity, tip:[title, rows]} 或 null
let topoP;
export async function mapChart(host, level, fillFn) {
  topoP ||= getJSON('geo/towns.topojson');
  const topo = await topoP;
  const geom = topo.objects[Object.keys(topo.objects)[0]];
  const fc = feature(topo, geom);
  // 東沙、太平島等遠方小島會讓縮放失真，各區塊只保留落在自己範圍內的多邊形
  const BOX = { main: [119.9, 21.8, 122.2, 25.5], 澎湖縣: [119.2, 23.1, 119.8, 23.8], 金門縣: [118.0, 24.3, 118.6, 24.6], 連江縣: [119.8, 25.8, 120.6, 26.5] };
  const clip = (f, [x0, y0, x1, y1]) => {
    const g = f.geometry;
    const polys = g.type === 'Polygon' ? [g.coordinates] : g.coordinates;
    const keep = polys.filter((p) => p[0].every(([x, y]) => x >= x0 && x <= x1 && y >= y0 && y <= y1));
    return keep.length ? { ...f, geometry: { type: 'MultiPolygon', coordinates: keep } } : null;
  };
  const islands = { 澎湖縣: 2, 金門縣: 1, 連江縣: 0 };
  const main = { type: 'FeatureCollection', features: fc.features.filter((f) => !(f.properties.COUNTYNAME in islands)).map((f) => clip(f, BOX.main)).filter(Boolean) };
  const W = 600, Hh = 740;
  const svg = s('svg', { viewBox: `0 0 ${W} ${Hh}`, role: 'img', 'aria-label': '臺灣鄉鎮市區地圖' });
  const wrap = h('div', { class: 'map' }, svg);
  host.replaceChildren(wrap);
  const tip = tipFor(wrap);
  const draw = (features, proj) => {
    const path = geoPath(proj);
    for (const f of features) {
      const r = fillFn(f.properties.COUNTYNAME, f.properties.TOWNNAME);
      const p = s('path', { d: path(f), fill: r?.fill || '#e6dfd0', 'fill-opacity': r?.opacity ?? 1 });
      p.addEventListener('pointermove', (e) => {
        const b = wrap.getBoundingClientRect();
        const t = r?.tip || [`${f.properties.COUNTYNAME}${f.properties.TOWNNAME}`, [{ text: '無對應資料' }]];
        tip.show(e.clientX - b.left, e.clientY - b.top, t[0], t[1]);
      });
      p.addEventListener('pointerleave', () => tip.hide());
      svg.append(p);
    }
  };
  draw(main.features, geoMercator().fitExtent([[190, 10], [W - 10, Hh - 10]], main));
  Object.entries(islands).forEach(([name, slot]) => {
    const fs = fc.features.filter((f) => f.properties.COUNTYNAME === name).map((f) => clip(f, BOX[name])).filter(Boolean);
    const y = 10 + slot * 175;
    svg.append(s('rect', { x: 10, y, width: 160, height: 160, fill: 'none', stroke: '#e4dccb' }));
    svg.append(s('text', { x: 16, y: y + 16 }, name));
    draw(fs, geoMercator().fitExtent([[18, y + 22], [162, y + 154]], { type: 'FeatureCollection', features: fs }));
  });
}

// 區間圖：rows = [{label, est, lo, hi}]，值為百分比
export function intervalChart(host, rows, { color, min = 0, max = 100 }) {
  const rowH = 26, W = 760, m = { l: 90, r: 24, t: 8, b: 24 };
  const H = m.t + m.b + rows.length * rowH;
  const X = (v) => m.l + ((Math.min(Math.max(v, min), max) - min) / (max - min)) * (W - m.l - m.r);
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': '各縣市推估區間，數字見下方資料表' });
  for (let v = min; v <= max; v += 10) {
    svg.append(s('line', { x1: X(v), x2: X(v), y1: m.t, y2: H - m.b, stroke: '#ece4d3' }));
    svg.append(s('text', { x: X(v), y: H - 6, 'text-anchor': 'middle' }, `${v}%`));
  }
  rows.forEach((r, i) => {
    const y = m.t + i * rowH + rowH / 2;
    svg.append(s('text', { x: m.l - 8, y: y + 4, 'text-anchor': 'end' }, r.label));
    svg.append(s('line', { x1: X(r.lo), x2: X(r.hi), y1: y, y2: y, stroke: color, 'stroke-width': 2, 'stroke-opacity': 0.55 }));
    svg.append(s('circle', { cx: X(r.est), cy: y, r: 4.5, fill: color, stroke: '#fffdf8', 'stroke-width': 2 }));
  });
  host.replaceChildren(h('div', { class: 'chart' }, svg));
}

export { townKey };
