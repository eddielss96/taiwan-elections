import './style.css';
import { h, fmt, pct, getJSON, setParties, party, inkOn, townKey } from './util.js';
import { lineChart, mapChart, intervalChart } from './charts.js';

const main = document.getElementById('main');
const NAV = [['#/', '首頁'], ['#/elections', '選舉'], ['#/trends', '趨勢'], ['#/analysis', '分析'], ['#/forecast', '推估'], ['#/search', '搜尋']];
let meta, forecastHidden = false;

const byDate = (a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0);
const winnerOf = (sc) => sc.cands.find((r) => r[4]) || [...sc.cands].sort((a, b) => b[3] - a[3])[0];
const total = (sc) => sc.cands.reduce((s, r) => s + r[3], 0);
const dataPath = (p) => `data/${p}`;

function renderNav() {
  const cur = location.hash.split('?')[0] || '#/';
  const nav = document.getElementById('nav');
  nav.replaceChildren(h('span', { class: 'ink' }), ...NAV.filter(([href]) => !(href === '#/forecast' && forecastHidden)).map(([href, label]) => {
    const on = href === '#/' ? cur === '#/' : cur.startsWith(href) || (href === '#/elections' && cur.startsWith('#/e/'));
    return h('a', { href, 'aria-current': on ? 'page' : null }, label);
  }));
  moveInk();
}
function moveInk() {
  const nav = document.getElementById('nav');
  const a = nav.querySelector('a[aria-current]'); const ink = nav.querySelector('.ink');
  if (!ink) return;
  if (!a) { ink.style.transform = 'scaleX(0)'; return; }
  ink.style.transform = `translateX(${a.offsetLeft}px) scaleX(${a.offsetWidth})`;
}
window.addEventListener('resize', moveInk);
const REDUCE = matchMedia('(prefers-reduced-motion: reduce)').matches;
const skeleton = () => h('div', { class: 'skel', 'aria-busy': 'true', 'aria-label': '載入中' }, h('i'), h('i'), h('i'));
const COUNTY_ORDER = ['臺北市', '新北市', '基隆市', '桃園市', '新竹市', '新竹縣', '苗栗縣', '臺中市', '彰化縣', '南投縣', '雲林縣', '嘉義市', '嘉義縣', '臺南市', '高雄市', '屏東縣', '宜蘭縣', '花蓮縣', '臺東縣', '澎湖縣', '金門縣', '連江縣'];
const byCounty = (a, b) => { const i = COUNTY_ORDER.indexOf(a), j = COUNTY_ORDER.indexOf(b); return (i < 0 ? 99 : i) - (j < 0 ? 99 : j); };
// 數字由 0 滾動到目標
function countUp(el, text) {
  const m = /^[\d,]+$/.test(text) ? Number(text.replace(/,/g, '')) : null;
  if (m == null || REDUCE || m < 10) { el.textContent = text; return; }
  const t0 = performance.now(), D = 900;
  const step = (t) => { const k = Math.min(1, (t - t0) / D); el.textContent = fmt(Math.round(m * (1 - (1 - k) ** 3))); if (k < 1) requestAnimationFrame(step); else el.textContent = text; };
  requestAnimationFrame(step);
}
// 捲動進場
const io = 'IntersectionObserver' in window ? new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { rootMargin: '0px 0px -8% 0px' }) : null;
function reveal() { if (!io || REDUCE) return; main.querySelectorAll('section').forEach((el, i) => { if (i === 0) return; el.classList.add('rv'); io.observe(el); }); }

function setTitle(t) { document.title = t ? `${t}｜臺灣選舉紀錄` : '臺灣選舉紀錄'; }

// ---------- 共用元件 ----------
function candidateBars(sc) {
  const rows = [...sc.cands].sort((a, b) => b[3] - a[3]);
  const sum = total(sc) || 1;
  const max = rows[0]?.[3] || 1;
  return h('div', { class: 'bars' }, rows.map((r, i) => {
    const p = party(r[2]);
    const w = (r[3] / max) * 100;
    const label = `${pct((r[3] / sum) * 100)} · ${fmt(r[3])}`;
    const inside = w >= 38;
    return h('div', { class: 'bar', style: `--i:${i}` },
      h('div', { class: 'who' }, h('span', { class: 'dot', style: `background:${p.color}` }), r[1], r[4] ? h('span', { class: 'win', text: '當選' }) : null,
        h('small', { text: p.name })),
      h('div', { class: 'track' },
        h('div', { class: 'fill', style: `width:${w}%;background:${p.color}` }),
        h('span', { class: inside ? 'val' : 'val out', style: `${inside ? '' : `left:calc(${w}% + .5rem)`};${inside ? `color:${inkOn(p.color)};text-shadow:none` : ''}`, text: label })));
  }));
}

function stats(sc) {
  const items = [['有效票', fmt(sc.valid || total(sc))]];
  if (sc.cast) items.push(['投票數', fmt(sc.cast)]);
  if (sc.electors) items.push(['選舉人數', fmt(sc.electors)], ['投票率', pct((sc.cast / sc.electors) * 100)]);
  return h('div', { class: 'stats' }, items.map(([k, v]) => h('div', { class: 'stat' }, h('b', { class: 'num', text: v }), h('span', { text: k }))));
}

function legendOf(keys) {
  return h('div', { class: 'legend' }, keys.map((k) => { const p = party(k); return h('span', {}, h('span', { class: 'dot', style: `background:${p.color}` }), p.name); }));
}

// ---------- 首頁 ----------
async function homeView() {
  setTitle('');
  const latest = [...meta.contests].sort(byDate)[0].date;
  const cs = meta.contests.filter((c) => c.date === latest);
  const mayors = meta.contests.find((c) => c.date === latest && c.cat === 'municipal_mayor');
  const counties = meta.contests.find((c) => c.date === latest && c.cat === 'county_mayor');
  const years = meta.contests.map((c) => c.year);
  const root = h('div', {},
    h('section', { class: 'hero' }, h('h1', { text: '臺灣選舉紀錄' }),
      h('div', { class: 'stats' },
        h('div', { class: 'stat' }, h('b', { class: 'num', text: String(meta.contests.length) }), h('span', { text: '場選舉' })),
        h('div', { class: 'stat' }, h('b', { class: 'num', text: `${Math.min(...years)}–${Math.max(...years)}` }), h('span', { text: '年' })),
        h('div', { class: 'stat' }, h('b', { class: 'num', text: String(meta.contests.filter((c) => c.station).length) }), h('span', { text: '場可查投開票所' })))));
  if (mayors && counties) {
    const [m, c] = await Promise.all([getJSON(dataPath(`c/${mayors.file}.json`)), getJSON(dataPath(`c/${counties.file}.json`))]);
    const tally = {};
    for (const sc of c.scopes) { const w = winnerOf(sc); tally[w[2] || '無黨'] = (tally[w[2] || '無黨'] || 0) + 1; }
    const mx = Math.max(...Object.values(tally));
    root.append(h('section', {}, h('h2', { text: `${latest} 地方選舉` }),
      h('div', { class: 'grid2' },
        h('div', { class: 'card' }, h('h3', { text: '直轄市長' }), h('table', {}, h('tbody', {}, m.scopes.map((sc) => {
          const w = winnerOf(sc); const p = party(w[2]);
          return h('tr', {}, h('td', { text: sc.name }), h('td', {}, h('span', { class: 'dot', style: `background:${p.color}` }), w[1]), h('td', { class: 'r', text: pct((w[3] / total(sc)) * 100) }));
        }))), h('p', {}, h('a', { class: 'btn', href: `#/e/${mayors.file}`, text: '看完整結果' }))),
        h('div', { class: 'card' }, h('h3', { text: '縣市長當選席次' }), h('div', { class: 'bars' }, Object.entries(tally).sort((a, b) => b[1] - a[1]).map(([k, n]) => {
          const p = party(k);
          return h('div', { class: 'bar' }, h('div', { class: 'who' }, h('span', { class: 'dot', style: `background:${p.color}` }), p.name),
            h('div', { class: 'track' }, h('div', { class: 'fill', style: `width:${(n / mx) * 100}%;background:${p.color}` }), h('span', { class: 'val', style: `color:${inkOn(p.color)};text-shadow:none`, text: String(n) })));
        })), h('p', {}, h('a', { class: 'btn', href: `#/e/${counties.file}`, text: '看完整結果' }))))));
  }
  root.append(h('section', {}, h('h2', { text: '全部選舉' }), electionList(meta.contests.filter((c) => c.year >= 2016))),
    h('p', {}, h('a', { class: 'btn', href: '#/elections', text: '查看 1996 年起所有選舉' })));
  main.replaceChildren(root);
  main.querySelectorAll('.hero .stat b').forEach((el) => countUp(el, el.textContent));
}

function electionList(contests) {
  const groups = {};
  for (const c of contests) (groups[c.date] ||= []).push(c);
  return h('div', { class: 'elist' }, Object.keys(groups).sort().reverse().map((d) => h('div', { class: 'erow' }, h('time', { datetime: d, text: d }),
    h('div', { class: 'chips' }, groups[d].map((c) => h('a', { class: 'chip', href: `#/e/${c.file}`, text: c.label.slice(5) }))))));
}

function electionsView() {
  setTitle('選舉');
  const years = [...new Set(meta.contests.map((c) => c.year))].sort((a, b) => b - a);
  const cats = [...new Set(meta.contests.map((c) => c.label.slice(5)))];
  let year = '', cat = '';
  const out = h('div', {});
  const count = h('p', { class: 'count', 'aria-live': 'polite' });
  const seg = (items, get, set) => {
    const box = h('div', { class: 'seg', role: 'group' });
    const paint = () => [...box.children].forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === get())));
    box.append(...items.map(([v, label]) => h('button', { type: 'button', 'data-v': v, 'aria-pressed': 'false', text: label, onclick: () => { set(v); paint(); draw(); } })));
    paint();
    return box;
  };
  const MAIN = ['總統副總統', '立法委員（區域）', '立法委員（不分區政黨票）', '縣市長', '直轄市長', '縣市議員（區域）', '直轄市議員（區域）', '鄉鎮市長', '村里長'];
  const catSeg = () => {
    const ordered = [...MAIN.filter((c) => cats.includes(c)), ...cats.filter((c) => !MAIN.includes(c))];
    const box = seg([['', '全部類別'], ...ordered.map((c) => [c, c])], () => cat, (v) => { cat = v; });
    const rest = [...box.children].filter((b) => b.dataset.v && !MAIN.includes(b.dataset.v));
    const more = h('button', { type: 'button', 'aria-expanded': 'false', text: `更多 ${rest.length}` });
    const sync = () => { const open = more.getAttribute('aria-expanded') === 'true'; rest.forEach((b) => { b.hidden = !open && b.dataset.v !== cat; }); more.textContent = open ? '收合' : `更多 ${rest.length}`; };
    more.addEventListener('click', () => { more.setAttribute('aria-expanded', String(more.getAttribute('aria-expanded') !== 'true')); sync(); });
    box.addEventListener('click', sync);
    box.append(more); sync();
    return box;
  };
  const draw = () => {
    const list = meta.contests.filter((c) => (!year || c.year === +year) && (!cat || c.label.slice(5) === cat));
    count.textContent = `${list.length} 場`;
    out.replaceChildren(list.length ? electionList(list) : h('p', { class: 'empty', text: '沒有符合的選舉。' }));
  };
  main.replaceChildren(h('h1', { text: '選舉' }),
    h('div', { class: 'filters' },
      seg([['', '全部年份'], ...years.map((y) => [String(y), String(y)])], () => year, (v) => { year = v; }),
      catSeg(), count), out);
  draw();
}

// ---------- 單一選舉 ----------
async function electionView(file, q) {
  const m = meta.contests.find((c) => c.file === file);
  if (!m) { main.replaceChildren(h('p', { class: 'empty', text: '找不到這場選舉。' })); return; }
  setTitle(m.label);
  main.replaceChildren(skeleton());
  const c = await getJSON(dataPath(`c/${file}.json`));
  const root = h('div', {}, h('h1', { text: c.label }), h('p', { class: 'num', style: 'color:var(--ink-2)', text: c.date }));
  if (c.scopes.length === 1) {
    root.append(h('section', {}, stats(c.scopes[0]), h('div', { class: 'card', style: 'margin-top:1.5rem' }, candidateBars(c.scopes[0]))));
  } else {
    root.append(scopeList(c, q));
  }
  if (m.map) root.append(h('section', {}, h('h2', { text: '鄉鎮市區地圖' }), h('div', { id: 'mapHost' })));
  if (c.stCounties?.length) root.append(stationSection(c, file));
  main.replaceChildren(root);
  main.querySelectorAll('.stats .stat b').forEach((el) => countUp(el, el.textContent));
  if (m.map) mapSection(c, document.getElementById('mapHost'));
}

function scopeList(c, q) {
  const box = h('input', { type: 'search', placeholder: '搜尋選區或候選人', 'aria-label': '搜尋選區或候選人', value: q || '' });
  const out = h('div', {});
  const PAGE = 40;
  let page = 0;
  const draw = () => {
    const k = box.value.trim();
    const list = k ? c.scopes.filter((sc) => sc.name.includes(k) || sc.cands.some((r) => r[1].includes(k))) : c.scopes;
    const pages = Math.max(1, Math.ceil(list.length / PAGE));
    page = Math.min(page, pages - 1);
    const items = list.slice(page * PAGE, page * PAGE + PAGE).map((sc) => {
      const w = winnerOf(sc); const p = party(w[2]);
      const d = h('details', { class: 'town' }, h('summary', {}, h('span', { text: sc.name || '（未命名）' }), '　', h('span', { class: 'dot', style: `background:${p.color}` }), w[1], h('span', { class: 'num', style: 'color:var(--ink-2)', text: `　${pct((w[3] / (total(sc) || 1)) * 100)}` })));
      d.addEventListener('toggle', () => { if (d.open && d.children.length === 1) d.append(h('div', { style: 'padding:.6rem 0 1rem' }, candidateBars(sc), stats(sc))); });
      return d;
    });
    out.replaceChildren(h('p', { style: 'color:var(--ink-2)', text: `${fmt(list.length)} 個選區` }), ...items,
      h('div', { class: 'pager' },
        h('button', { disabled: page === 0, onclick: () => { page--; draw(); } }, '上一頁'), h('span', { class: 'num', text: `${page + 1} / ${pages}` }),
        h('button', { disabled: page >= pages - 1, onclick: () => { page++; draw(); } }, '下一頁')));
  };
  box.addEventListener('input', () => { page = 0; draw(); });
  draw();
  return h('section', {}, h('h2', { text: '各選區結果' }), h('div', { class: 'toolbar' }, box), out);
}

function mapSection(c, host) {
  const idx = new Map();
  const scopeBy = new Map(c.scopes.map((s) => [s.id, s]));
  for (const [sc, county, town, votes] of c.towns || []) idx.set(townKey(county, town), { sc: scopeBy.get(sc), votes });
  const seen = new Set();
  mapChart(host, 'town', (county, town) => {
    const r = idx.get(townKey(county, town));
    if (!r) return null;
    const sum = r.votes.reduce((a, b) => a + b, 0) || 1;
    let wi = 0; r.votes.forEach((v, i) => { if (v > r.votes[wi]) wi = i; });
    const cand = r.sc.cands[wi]; const p = party(cand[2]);
    seen.add(cand[2] || '無黨');
    const share = r.votes[wi] / sum;
    return { fill: p.color, opacity: Math.min(1, 0.4 + share * 1.1),
      tip: [`${county}${town}`, r.sc.cands.map((x, i) => ({ color: party(x[2]).color, text: `${x[1]} ${pct((r.votes[i] / sum) * 100)}` }))] };
  }).then(() => host.prepend(legendOf([...seen])));
}

function stationSection(c, file) {
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': '縣市' });
  const out = h('div', {});
  const tools = h('div', { class: 'toolbar' });
  const pick = async (county) => {
    [...seg.children].forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === county)));
    out.replaceChildren(skeleton());
    tools.replaceChildren();
    const rows = await getJSON(dataPath(`s/${file}/${encodeURIComponent(county)}.json`));
    const scopeBy = new Map(c.scopes.map((s) => [s.id, s]));
    out.replaceChildren(...rows.map(([sc, town, vils]) => {
      const scope = scopeBy.get(sc);
      const cands = [...scope.cands].sort((a, b) => Number(a[0]) - Number(b[0]));
      const sumAll = vils.reduce((s, v) => s + v[1].reduce((t, st) => t + st[1].reduce((a, b) => a + b, 0), 0), 0);
      const d = h('details', { class: 'town' }, h('summary', {}, `${town}　`, h('span', { class: 'num', style: 'color:var(--ink-2)', text: `${fmt(sumAll)} 票・${vils.reduce((s, v) => s + v[1].length, 0)} 所` })));
      d.addEventListener('toggle', () => {
        if (!d.open || d.children.length > 1) return;
        d.append(h('div', { class: 'scroll sthead', tabindex: '0', role: 'region', 'aria-label': '投開票所明細，可捲動' }, h('table', {},
          h('thead', {}, h('tr', {}, h('th', { text: '村里' }), h('th', { text: '投開票所' }), cands.map((r) => h('th', { class: 'r', text: r[1].split(' / ')[0] })))),
          h('tbody', {}, vils.flatMap(([vn, sts]) => sts.map(([st, vs], i) => h('tr', {}, h('td', { text: i === 0 ? vn : '' }), h('td', { class: 'num', text: String(Number(st) || st) }), vs.map((v) => h('td', { class: 'r', text: fmt(v) })))))))));
      });
      return d;
    }));
    const all = [...out.querySelectorAll('details')];
    tools.replaceChildren(h('button', { class: 'pill', type: 'button', onclick: (e) => { const open = all.some((d) => !d.open); all.forEach((d) => { d.open = open; }); e.currentTarget.textContent = open ? '全部收合' : '全部展開'; } }, '全部展開'));
  };
  seg.append(...[...c.stCounties].sort(byCounty).map((k) => h('button', { type: 'button', 'data-v': k, 'aria-pressed': 'false', text: k, onclick: () => pick(k) })));
  return h('section', {}, h('h2', { text: '投開票所明細' }), seg, tools, out);
}

// ---------- 趨勢 ----------
async function trendsView() {
  setTitle('趨勢');
  const a = await getJSON(dataPath('analysis.json'));
  const root = h('div', {}, h('h1', { text: '趨勢' }));
  const block = (title, rows) => {
    const xs = rows.map((r) => r.year);
    const keys = [...new Set(rows.flatMap((r) => Object.keys(r.shares)))].filter((k) => rows.some((r) => (r.shares[k] || 0) >= 4))
      .sort((x, y) => Math.max(...rows.map((r) => r.shares[y] || 0)) - Math.max(...rows.map((r) => r.shares[x] || 0)));
    const series = keys.map((k) => ({ name: party(k).name, color: party(k).color, values: rows.map((r) => r.shares[k] ?? null) }));
    const host = h('div', {});
    const turn = h('div', {});
    const table = h('details', { class: 'plain' }, h('summary', { text: '資料表' }), h('div', { class: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', { text: '年' }), series.map((s) => h('th', { class: 'r', text: s.name })), h('th', { class: 'r', text: '投票率' }))),
      h('tbody', {}, rows.map((r, i) => h('tr', {}, h('td', { text: r.year }), series.map((s) => h('td', { class: 'r', text: s.values[i] == null ? '–' : pct(s.values[i]) })), h('td', { class: 'r', text: pct(r.turnout) })))))));
    const sec = h('section', {}, h('h2', { text: title }), h('div', { class: 'card' }, legendOf(keys), host), h('h3', { style: 'margin-top:2rem', text: '投票率' }), h('div', { class: 'card', style: 'margin-top:.8rem' }, turn), table);
    queueMicrotask(() => {
      lineChart(host, { xs, series, yMax: 100 });
      lineChart(turn, { xs, series: [{ name: '投票率', color: '#1f1b16', values: rows.map((r) => r.turnout) }], yMin: 40, yMax: 100 });
    });
    return sec;
  };
  root.append(block('總統選舉得票率', a.trends.president), block('不分區政黨票得票率', a.trends.party_list));
  main.replaceChildren(root);
}

// ---------- 分析 ----------
const blend = (t) => { // t: -1（藍）… 1（綠）；中點為淺灰
  const mid = [239, 235, 224], kmt = [37, 125, 224], dpp = [0, 138, 23];
  const to = t < 0 ? kmt : dpp, k = Math.min(1, Math.abs(t));
  return `rgb(${mid.map((m, i) => Math.round(m + (to[i] - m) * k)).join(',')})`;
};
const inkRgb = (t) => (Math.abs(t) > 0.55 ? '#fff' : '#1f1b16');

async function analysisView() {
  setTitle('分析');
  const a = await getJSON(dataPath('analysis.json'));
  const margins = a.county.president_margin_dpp_minus_kmt;
  const years = Object.keys(margins).sort();
  const last = years[years.length - 1];
  const counties = Object.keys(margins[last]).sort((x, y) => margins[last][y] - margins[last][x]);
  const heat = h('div', { class: 'card scroll' }, h('table', {},
    h('thead', {}, h('tr', {}, h('th', { text: '縣市' }), years.map((y) => h('th', { class: 'r', text: y })))),
    h('tbody', {}, counties.map((c) => h('tr', {}, h('td', { text: c }), years.map((y) => {
      const v = margins[y][c];
      return h('td', { class: 'r', style: v == null ? '' : `background:${blend(v / 40)};color:${inkRgb(v / 40)}`, text: v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(1)}` });
    }))))));
  const mapHost = h('div', {});
  const sw = new Map(a.swing.map((r) => [townKey(r[0], r[1]), r]));
  const yi = a.swing_years;
  const i24 = yi.indexOf(2024), i20 = yi.indexOf(2020);
  mapChart(mapHost, 'town', (county, town) => {
    const r = sw.get(townKey(county, town));
    if (!r) return null;
    const d = r[2 + i24] - r[2 + i20];
    return { fill: blend(d / 30), opacity: 1, tip: [`${county}${town}`, [{ text: `2020 差距 ${r[2 + i20] > 0 ? '+' : ''}${r[2 + i20]}` }, { text: `2024 差距 ${r[2 + i24] > 0 ? '+' : ''}${r[2 + i24]}` }, { text: `變化 ${d > 0 ? '+' : ''}${d.toFixed(1)}` }]] };
  });
  const list = (side) => h('div', { class: 'card' }, h('h3', { text: side === '綠' ? '民進黨穩固鄉鎮' : '國民黨穩固鄉鎮' }),
    h('table', {}, h('tbody', {}, a.strongholds.filter((x) => x[2] === side).slice(0, 10).map((x) => h('tr', {}, h('td', { text: `${x[0]}${x[1]}` }), h('td', { class: 'r', text: `${Math.abs(x[3]).toFixed(1)} 點` }))))));
  const root = h('div', {}, h('h1', { text: '分析' }),
    h('section', {}, h('h2', { text: '總統選舉各縣市差距（民進黨減國民黨，百分點）' }), h('p', { class: 'note', text: '綠色為民進黨領先，藍色為國民黨領先。' }), heat),
    h('section', {}, h('h2', { text: '2020 至 2024 差距變化' }), h('p', { class: 'note', text: '綠色為往民進黨移動，藍色為往國民黨移動；2024 年有第三位主要候選人。' }), mapHost),
    h('section', {}, h('h2', { text: '穩固鄉鎮（2012–2024 四屆總統選舉同向，平均差距 10 點以上）' }), h('div', { class: 'grid2' }, list('綠'), list('藍'))),
    h('section', {}, h('h2', { text: '現任者連任' }), h('div', { class: 'card scroll' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', { text: '選舉' }), h('th', { text: '日期' }), h('th', { class: 'r', text: '現任參選' }), h('th', { class: 'r', text: '當選' }), h('th', { class: 'r', text: '連任率' }))),
      h('tbody', {}, a.incumbency.map((r) => h('tr', {}, h('td', { text: r.label }), h('td', { class: 'num', text: r.date }), h('td', { class: 'r', text: r.running }), h('td', { class: 'r', text: r.won }), h('td', { class: 'r', text: pct((r.won / r.running) * 100, 0) }))))))));
  main.replaceChildren(root);
}

// ---------- 推估 ----------
async function forecastView() {
  setTitle('推估');
  const f = await getJSON(dataPath('forecast.json'));
  if (f.hidden) { main.replaceChildren(h('h1', { text: '推估' }), h('p', { class: 'note', style: 'margin-top:1.5rem', text: '選舉日前 10 日起至投票結束，依法暫停提供推估。' })); return; }
  const [DPP, KMT] = f.parties;
  const lastNat = f.national_history[f.national_history.length - 1];
  const mk = (name, init) => { const el = h('input', { type: 'range', min: 20, max: 60, step: 0.5, value: init, 'aria-label': name }); const out = h('output', { class: 'num', text: `${init}%` }); return { el, out, init, name }; };
  const sd = mk('民進黨全國得票率', lastNat[DPP]); const sk = mk('國民黨全國得票率', lastNat[KMT]);
  const hostD = h('div', {}); const hostK = h('div', {});
  const tbody = h('tbody', {});
  const draw = () => {
    sd.out.textContent = `${sd.el.value}%`; sk.out.textContent = `${sk.el.value}%`;
    const rows = (p, nat) => f.counties.map((c) => ({ label: c.county, est: +nat + c[p], lo: +nat + c[p] - f.interval_pp, hi: +nat + c[p] + f.interval_pp })).sort((a, b) => b.est - a.est);
    const rd = rows(DPP, sd.el.value), rk = rows(KMT, sk.el.value);
    intervalChart(hostD, rd, { color: party(DPP).color, min: 0, max: 100 });
    intervalChart(hostK, rk, { color: party(KMT).color, min: 0, max: 100 });
    const km = new Map(rk.map((r) => [r.label, r]));
    tbody.replaceChildren(...rd.map((r) => { const k = km.get(r.label); return h('tr', {}, h('td', { text: r.label }), h('td', { class: 'r', text: `${r.est.toFixed(1)}（${Math.max(0, r.lo).toFixed(1)}–${Math.min(100, r.hi).toFixed(1)}）` }), h('td', { class: 'r', text: `${k.est.toFixed(1)}（${Math.max(0, k.lo).toFixed(1)}–${Math.min(100, k.hi).toFixed(1)}）` })); }));
  };
  sd.el.addEventListener('input', draw); sk.el.addEventListener('input', draw);
  const hist = h('table', {}, h('thead', {}, h('tr', {}, h('th', { text: '年' }), h('th', { class: 'r', text: '民進黨' }), h('th', { class: 'r', text: '國民黨' }))),
    h('tbody', {}, f.national_history.map((r) => h('tr', {}, h('td', { text: r.year }), h('td', { class: 'r', text: pct(r[DPP]) }), h('td', { class: 'r', text: pct(r[KMT]) })))));
  const bt = h('table', {}, h('thead', {}, h('tr', {}, h('th', { text: '預測屆次' }), h('th', { class: 'r', text: '民進黨平均誤差（延續）' }), h('th', { class: 'r', text: '民進黨平均誤差（收縮）' }), h('th', { class: 'r', text: '國民黨平均誤差（延續）' }), h('th', { class: 'r', text: '國民黨平均誤差（收縮）' }))),
    h('tbody', {}, f.backtest.map((r) => h('tr', {}, h('td', { text: r.year }), h('td', { class: 'r', text: r[DPP].mae_persistence }), h('td', { class: 'r', text: r[DPP].mae_shrinkage }), h('td', { class: 'r', text: r[KMT].mae_persistence }), h('td', { class: 'r', text: r[KMT].mae_shrinkage })))));
  const root = h('div', {}, h('h1', { text: '推估' }),
    h('p', { class: 'note', style: 'margin-top:1.5rem', text: `僅依歷屆得票資料推估，不含民調，不是預測保證。全國走勢無法由歷史推得（歷屆全國得票率平均變動 ${f.national_swing_mean_abs} 點），請自行設定情境；縣市相對全國的偏離，回溯驗證的區間為正負 ${f.interval_pp} 點。` }),
    h('section', {}, h('h2', { text: `${f.target}情境` }), h('div', { class: 'card' },
      [sd, sk].map((x) => h('label', { class: 'slider' }, x.name, x.el, x.out)),
      h('button', { class: 'pill', type: 'button', style: 'margin-top:.8rem', onclick: () => { sd.el.value = sd.init; sk.el.value = sk.init; draw(); } }, '還原為 2024 年'))),
    h('section', {}, h('h2', { text: '民進黨各縣市推估' }), h('div', { class: 'card' }, hostD)),
    h('section', {}, h('h2', { text: '國民黨各縣市推估' }), h('div', { class: 'card' }, hostK)),
    h('section', {}, h('h2', { text: '推估值' }), h('div', { class: 'card scroll' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', { text: '縣市' }), h('th', { class: 'r', text: '民進黨 %（區間）' }), h('th', { class: 'r', text: '國民黨 %（區間）' }))), tbody))),
    h('section', {}, h('h2', { text: '回溯驗證' }), h('div', { class: 'card scroll' }, bt, h('p', { style: 'color:var(--ink-2)', text: `預測第 t 屆只用 t 以前的資料；單位為縣市相對全國偏離的平均誤差（百分點）。採用模型：${f.model === 'shrinkage' ? '收縮' : '延續'}。` }))),
    h('section', {}, h('h2', { text: '歷屆全國得票率' }), h('div', { class: 'card' }, hist)));
  main.replaceChildren(root);
  draw();
}

// ---------- 搜尋 ----------
async function searchView(q) {
  setTitle('搜尋');
  const box = h('input', { type: 'search', placeholder: '候選人姓名', 'aria-label': '候選人姓名', value: q || '' });
  const out = h('div', {});
  main.replaceChildren(h('h1', { text: '搜尋' }), h('div', { class: 'toolbar', style: 'margin-top:1.5rem' }, box), out);
  const idx = await getJSON(dataPath('search.json'));
  const draw = () => {
    const k = box.value.trim();
    if (!k) { out.replaceChildren(); return; }
    const hits = idx.filter((r) => r[0].includes(k));
    out.replaceChildren(h('p', { style: 'color:var(--ink-2)', text: `${fmt(hits.length)} 筆${hits.length > 100 ? '，顯示前 100 筆' : ''}` }),
      h('div', { class: 'card scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['姓名', '政黨', '年', '選區', ''].map((t) => h('th', { text: t })))),
        h('tbody', {}, hits.slice(0, 100).map((r) => h('tr', {}, h('td', {}, h('a', { href: `#/e/${r[2]}?q=${encodeURIComponent(r[0])}`, text: r[0] })), h('td', { text: party(r[1]).name }), h('td', { text: r[4] }), h('td', { text: r[3] }), h('td', { text: r[5] ? '當選' : '' })))))));
  };
  box.addEventListener('input', draw);
  draw();
}

// ---------- 路由 ----------
async function route() {
  renderNav();
  const [path, qs] = (location.hash || '#/').slice(1).split('?');
  const q = new URLSearchParams(qs || '').get('q') || '';
  window.scrollTo(0, 0);
  const bar = document.getElementById('progress');
  bar.className = 'progress'; void bar.offsetWidth; bar.classList.add('run');
  try {
    if (path === '/' || path === '') await homeView();
    else if (path === '/elections') electionsView();
    else if (path.startsWith('/e/')) await electionView(decodeURIComponent(path.slice(3)), q);
    else if (path === '/trends') await trendsView();
    else if (path === '/analysis') await analysisView();
    else if (path === '/forecast') await forecastView();
    else if (path === '/search') await searchView(q);
    else main.replaceChildren(h('p', { class: 'empty', text: '找不到頁面。' }));
  } catch (e) {
    console.error(e);
    main.replaceChildren(h('p', { class: 'empty', text: '載入失敗，請重新整理。' }));
  }
  bar.classList.replace('run', 'done');
  reveal();
  main.querySelectorAll('.scroll').forEach((el) => { el.tabIndex = 0; el.setAttribute('role', 'region'); el.setAttribute('aria-label', '資料表，可捲動'); });
  main.focus({ preventScroll: true });
}

async function boot() {
  const [m, p, f] = await Promise.all([getJSON(dataPath('meta.json')), getJSON(dataPath('parties.json')), getJSON(dataPath('forecast.json')).catch(() => ({ hidden: true }))]);
  meta = m; setParties(p); forecastHidden = !!f.hidden;
  document.getElementById('foot').replaceChildren(h('p', { text: `資料來源：中央選舉委員會選舉資料庫（政府資料開放授權條款第 1 版）。行政區界線：內政部國土測繪中心。更新日期：${m.built}。` }));
  window.addEventListener('hashchange', route);
  const top = h('button', { class: 'totop', type: 'button', 'aria-label': '回到頂端', text: '↑', onclick: () => window.scrollTo({ top: 0, behavior: REDUCE ? 'auto' : 'smooth' }) });
  document.body.append(top);
  window.addEventListener('scroll', () => top.classList.toggle('show', scrollY > 700), { passive: true });
  route();
}
boot();
