// 小工具：建立元素、格式化、資料載入。一律用 textContent，避免把資料當 HTML 注入。
export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export const fmt = (n) => (n == null ? '–' : Number(n).toLocaleString('en-US'));
export const pct = (x, d = 1) => (x == null || Number.isNaN(x) ? '–' : `${x.toFixed(d)}%`);

const cache = new Map();
export function getJSON(path) {
  if (!cache.has(path)) {
    cache.set(path, fetch(path).then((r) => {
      if (!r.ok) throw new Error(`${path} ${r.status}`);
      return r.json();
    }));
  }
  return cache.get(path);
}

let parties = {};
export const setParties = (p) => { parties = p; };
export function party(key) {
  const p = parties[key];
  const names = { 連署: '連署（無政黨）', 無黨: '無黨籍' };
  return { name: p?.name || names[key] || key || '其他', color: p?.color || '#8c8c8c', camp: p?.camp };
}

// 白字在這些顏色上對比不足時改用深字
export function inkOn(hex) {
  const n = parseInt(hex.slice(1), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    v /= 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.4 ? '#1f1b16' : '#ffffff';
}

export const stripTown = (t) => (t || '').replace(/[鄉鎮市區]$/, '');
export const townKey = (county, town) => `${county}|${stripTown(town)}`;
