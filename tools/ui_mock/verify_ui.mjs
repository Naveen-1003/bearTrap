// Browser checks for the defender dashboard against the mock server (no Docker needed).
//   cd frontend && npx vite build --config vite.dashboard.config.js
//   node tools/ui_mock/mock_server.mjs &              (PORT=5198 by default here; set BASE to change)
//   node tools/ui_mock/verify_ui.mjs [outDir]         exit code 1 on any failure
// Checks: every view in both themes (no console errors, correct data-theme, no horizontal overflow at 1440/1024/390),
// the locators used by scripts/browser/browser_test.py, theme switch + persistence + System following the OS,
// hash routing, cross-view links, nothing sensitive in storage, and a text-contrast audit (WCAG AA) per theme.
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { launch } from './cdp.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const MOCK = path.join(here, 'mock_server.mjs');
const children = [];
// Each fault scenario gets its own mock instance (ports 5290+); the clean one is also started here unless BASE is given.
function startMock(port, fault = '') {
  const c = spawn(process.execPath, [MOCK], { env: { ...process.env, PORT: String(port), MOCK_FAULT: fault }, stdio: 'ignore' });
  children.push(c);
  return `http://localhost:${port}`;
}
const BASE = process.env.BASE || startMock(5290);
const BASE_HUGE = startMock(5291, 'huge-input');
const BASE_BAD = startMock(5292, 'bad-shapes');
const BASE_500 = startMock(5293, 'api-500');
await new Promise((r) => setTimeout(r, 1500));
process.on('exit', () => children.forEach((c) => { try { c.kill(); } catch { /* ignore */ } }));
const OUT = process.argv[2] || path.join(process.env.TEMP || '.', 'verify_ui');
fs.mkdirSync(OUT, { recursive: true });
const RICH = '11111111-1111-4111-8111-111111111111';
const BOT = '22222222-2222-4222-8222-222222222222';
const VIEWS = ['feed', 'investigation', 'dossier', 'replay', 'case', 'vaccines'];
const NOISE = /WebSocket|ws:\/\/|net::ERR/;

let pass = 0;
let fail = 0;
const failures = [];
const ok = (name) => { pass += 1; console.log(`  PASS  ${name}`); };
const bad = (name, detail = '') => { fail += 1; failures.push(name); console.log(`  FAIL  ${name}  ${detail}`); };
const check = (cond, name, detail) => (cond ? ok(name) : bad(name, detail));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const realErrors = (b) => b.errors.filter((e) => !NOISE.test(e));

const CONTRAST_JS = `(() => {
  const parse = (c) => { const m = c.match(/rgba?\\(([^)]+)\\)/); if (!m) return null; const p = m[1].split(/[ ,\\/]+/).filter(Boolean).map(Number); return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 }; };
  const lin = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const L = (c) => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  const over = (top, bot) => ({ r: top.r * top.a + bot.r * (1 - top.a), g: top.g * top.a + bot.g * (1 - top.a), b: top.b * top.a + bot.b * (1 - top.a), a: 1 });
  const bgOf = (el) => {
    const stack = [];
    for (let e = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor); if (c && c.a > 0) stack.push(c); if (c && c.a >= 1) break; }
    let base = { r: 255, g: 255, b: 255, a: 1 };
    const bodyBg = parse(getComputedStyle(document.body).backgroundColor); if (bodyBg && bodyBg.a > 0) base = over(bodyBg, base);
    for (let i = stack.length - 1; i >= 0; i--) base = over(stack[i], base);
    return base;
  };
  const out = [];
  const seen = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const n = walker.currentNode; const txt = n.textContent.trim(); if (!txt) continue;
    const el = n.parentElement; if (!el) continue;
    if (el.closest('.sr-only, [aria-hidden="true"]')) continue;
    const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
    if (parseFloat(cs.opacity) < 1) continue;
    const isSvg = el instanceof SVGElement;
    const fg0 = parse(isSvg ? cs.fill : cs.color); if (!fg0) continue;
    let bg = bgOf(el);
    if (isSvg) { el.scrollIntoView({ block: "center", inline: "center" }); const r2 = el.getBoundingClientRect(); const hit = document.elementsFromPoint(r2.left + r2.width / 2, r2.top + r2.height / 2).find((x) => x !== el && x instanceof SVGElement && /^(rect|path|circle|ellipse|polygon)$/i.test(x.tagName) && (() => { const f = parse(getComputedStyle(x).fill); return f && f.a > 0; })()); if (hit) bg = over(parse(getComputedStyle(hit).fill), bg); }
    const fg = fg0.a < 1 ? over(fg0, bg) : fg0;
    const l1 = L(fg), l2 = L(bg); const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    const px = parseFloat(cs.fontSize); const bold = parseInt(cs.fontWeight, 10) >= 700;
    const need = (px >= 24 || (px >= 18.66 && bold)) ? 3 : 4.5;
    if (ratio < need) { const key = el.tagName + '|' + txt.slice(0, 30) + '|' + ratio.toFixed(2); if (seen.has(key)) continue; seen.add(key); out.push({ text: txt.slice(0, 40), ratio: Number(ratio.toFixed(2)), need, px, fg: cs.color, tag: el.tagName, cls: (el.className && el.className.baseVal === undefined ? el.className : '').toString().slice(0, 60) }); }
  }
  return out;
})()`;

const b = await launch({ width: 1440, height: 900 });
const go = async (theme, view, sid = RICH, w = 1440, h = 900, settle = 1300) => {
  await b.setViewport(w, h, w < 500);
  await b.goto(`${BASE}/?t=${theme}#view=${view}${sid ? `&s=${sid}` : ''}`, settle);
};
const overflow = () => b.eval('document.documentElement.scrollWidth - innerWidth');

console.log('== 1. Every view, both themes, three widths');
for (const theme of ['light', 'dark']) {
  for (const view of VIEWS) {
    for (const [w, h] of [[1440, 900], [1024, 768], [390, 844]]) {
      await go(theme, view, RICH, w, h);
      const t = await b.eval('document.documentElement.dataset.theme');
      const o = await overflow();
      const empty = (await b.eval('document.body.innerText.length')) > 300;
      check(t === theme && o <= 1 && empty, `${theme} ${view} @${w}: theme applied, no page overflow, content rendered`, `theme=${t} overflow=${o} content=${empty}`);
      if (w === 1440) await b.screenshot(path.join(OUT, `${theme}_${view}.png`));
    }
    check(realErrors(b).length === 0, `${theme} ${view}: no console errors`, realErrors(b).slice(0, 2).join(' | '));
    b.errors.length = 0;
  }
}

console.log('== 2. Locators used by scripts/browser/browser_test.py');
await go('light', 'feed');
const txt = async () => (await b.text()).replace(/\s+/g, ' ');
check((await txt()).includes('Live Event Telemetry'), 'Live Feed shows "Live Event Telemetry"');
await b.click('nav[aria-label="Defender views"] button', 'Dossier & Actions');
check((await txt()).includes('MITRE ATT&CK Mapping'), 'Dossier & Actions shows "MITRE ATT&CK Mapping"');
await b.click('nav[aria-label="Defender views"] button', 'Session Replay');
check(await b.eval(`!!document.querySelector('[aria-label="Replay timeline scrubber"]')`), 'Session Replay has the "Replay timeline scrubber"');
await go('light', 'vaccines', BOT);
check((await txt()).includes('Auto-Vaccination Rules'), 'Vaccination & Metrics shows "Auto-Vaccination Rules"');
check(await b.eval(`[...document.querySelectorAll('button')].some(x => /Vaccinate & Block/.test(x.innerText))`), 'a "Vaccinate & Block" button exists');
await b.click('nav[aria-label="Defender views"] button', 'Live Feed');
check((await txt()).includes('Live Event Telemetry'), 'back on Live Feed');
// each Playwright name-substring locator must match exactly one button (strict mode)
for (const name of ['Dossier & Actions', 'Session Replay', 'Vaccination & Metrics', 'Live Feed', 'Sign out']) {
  const n = await b.eval(`[...document.querySelectorAll('button')].filter(x => ((x.innerText || '') + ' ' + (x.getAttribute('aria-label') || '')).toLowerCase().includes(${JSON.stringify(name.toLowerCase())})).length`);
  check(n === 1, `exactly one button matches "${name}" on the live view`, `matches=${n}`);
}
check(/\d+\.\d+\.\d+\.\d+/.test(await txt()), 'an attacker IP is listed');

console.log('== 3. Theme switch');
await go('dark', 'feed');
for (const [label, expectTheme, stored] of [['Light', 'light', 'light'], ['Dark', 'dark', 'dark']]) {
  await b.click('[role="radio"]', label);
  const t = await b.eval('document.documentElement.dataset.theme');
  const s = await b.eval(`localStorage.getItem('bt-theme')`);
  check(t === expectTheme && s === stored, `${label} radio sets data-theme=${expectTheme} and saves it`, `theme=${t} stored=${s}`);
  check(await b.eval(`document.querySelector('[role="radio"][aria-checked="true"]').innerText.includes(${JSON.stringify(label)})`), `${label} radio is marked checked`);
}
await b.click('[role="radio"]', 'System');
check((await b.eval(`localStorage.getItem('bt-theme')`)) === null, 'System radio clears the saved choice');
await b.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
await b.goto(`${BASE}/#view=feed`, 1000);
await b.eval(`localStorage.removeItem('bt-theme')`);
await b.goto(`${BASE}/#view=feed`, 1000);
check((await b.eval('document.documentElement.dataset.theme')) === 'dark', 'System follows an OS dark preference on load');
await b.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] });
await sleep(500);
check((await b.eval('document.documentElement.dataset.theme')) === 'light', 'System follows a live OS change to light');
await b.send('Emulation.setEmulatedMedia', { features: [] });
const keys = await b.eval('JSON.stringify(Object.keys(localStorage).concat(Object.keys(sessionStorage)))');
check(!/token|secret|pass/i.test(keys), 'no token-like keys in browser storage', keys);

console.log('== 4. Hash routing and links');
await go('light', 'feed', null);
await b.click('nav[aria-label="Defender views"] button', 'Investigation');
check((await b.eval('location.hash')).startsWith('#view=investigation'), 'clicking a tab updates the hash');
await b.eval(`location.hash = '#view=case&s=${BOT}'`);
await sleep(600);
check((await txt()).includes('CASE FILE') && (await b.eval('location.hash')).includes(BOT), 'editing the hash switches view and session');
await b.eval(`location.hash = '#view=bogus&s=not-a-uuid'`);
await sleep(600);
check((await b.eval('document.body.innerText.length')) > 300 && realErrors(b).length === 0, 'an invalid hash does not break the page', realErrors(b).slice(0, 2).join('|'));
await go('light', 'investigation');
await b.click('button', 'Open case file');
check((await b.eval('location.hash')).startsWith('#view=case'), 'Investigation > "Open case file" opens the case file');
await go('light', 'feed');
await b.click('ul button, ul [role="button"]', '198.51.100.7').catch(async () => b.click('button', '198.51.100.7'));
check((await b.eval('location.hash')).includes(BOT), 'selecting an attacker in the rack puts its id in the hash');

console.log('== 5. Case file: redaction and export');
await go('light', 'case');
const caseText = await txt();
check(!/Fr0st|hunter2|PGPASSWORD=\w/.test(caseText), 'no obvious secrets in the rendered case file');
check(await b.eval(`!!document.querySelector('#case-file-root')`), 'case file root exists for printing');
await b.send('Emulation.setEmulatedMedia', { media: 'print' });
await sleep(300);
const printState = await b.eval(`(() => { const r = document.querySelector('#case-file-root'); const cs = getComputedStyle(r); const hdr = document.querySelector('header'); return { rootVisible: cs.visibility, hdr: hdr ? getComputedStyle(hdr).visibility : 'none', bg: cs.backgroundColor }; })()`);
check(printState.rootVisible === 'visible' && printState.hdr !== 'visible', 'print media: case file visible, dashboard chrome hidden', JSON.stringify(printState));
await b.send('Emulation.setEmulatedMedia', { media: '' });

console.log('== 6. Contrast audit (WCAG AA text)');
for (const theme of ['light', 'dark']) {
  for (const view of VIEWS) {
    await go(theme, view);
    const fails = await b.eval(CONTRAST_JS);
    check(fails.length === 0, `${theme} ${view}: all visible text meets contrast`, JSON.stringify(fails.slice(0, 4)));
  }
}

console.log('== 7. Hostile data and failure handling');
const gotoBase = async (base, theme, view, sid = RICH, w = 1440, h = 900, settle = 600) => {
  await b.setViewport(w, h, w < 500);
  await b.goto(`${base}/?t=${theme}#view=${view}${sid ? `&s=${sid}` : ''}`, settle);
};
const waitFor = async (expr, ms = 8000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { try { if (await b.eval(expr)) return Date.now() - t0; } catch { /* page not ready */ } await sleep(100); } return -1; };
b.errors.length = 0;
for (const [view, marker] of [['case', 'CASE FILE'], ['investigation', 'Route through the trap']]) {
  await gotoBase(BASE_HUGE, 'light', view, RICH, 1440, 900, 100);
  const ms = await waitFor(`document.body.innerText.includes(${JSON.stringify(marker)})`, 10000);
  check(ms >= 0 && ms < 3000, `${view}: 120-300 KB hostile event inputs render in under 3 s`, `took ${ms} ms`);
  const redacted = !/x{50}/.test(await b.text());
  check(redacted, `${view}: a 100 KB "pass=xxxx" value is not shown`);
}
check(realErrors(b).length === 0, 'hostile inputs: no console errors', realErrors(b).slice(0, 2).join(' | '));
b.errors.length = 0;
for (const view of VIEWS) {
  await gotoBase(BASE_BAD, 'dark', view, RICH, 1440, 900, 1200);
  const alive = await b.eval(`!!document.querySelector('nav[aria-label="Defender views"]') && document.body.innerText.length > 200`);
  check(alive, `malformed API data (${view}): the dashboard shell survives`);
}
await gotoBase(BASE_BAD, 'dark', 'case', RICH, 1440, 900, 1200);
await b.click('nav[aria-label="Defender views"] button', 'Live Feed');
check((await txt()).includes('Live Event Telemetry'), 'after a broken view you can still switch to another view');
for (const view of ['dossier', 'replay', 'investigation', 'case']) {
  await gotoBase(BASE_500, 'light', view, RICH, 1440, 900, 1200);
  check(await b.eval(`!!document.querySelector('nav[aria-label="Defender views"]')`), `API 500 (${view}): the shell survives`);
}
await gotoBase(BASE, 'light', 'feed', '99999999-9999-4999-8999-999999999999', 1440, 900, 1500);
check(!(await b.eval('location.hash')).includes('99999999'), 'an unknown session id in the link is dropped');
await gotoBase(BASE, 'light', 'feed', null, 1440, 900, 800);
await b.eval(`location.hash = '#view=bogus'`);
await sleep(500);
check(/#view=(feed|investigation|dossier|replay|case|vaccines)/.test(await b.eval('location.hash')), 'an invalid #view is rewritten to a valid one');
await gotoBase(BASE, 'light', 'vaccines', null, 1100, 800, 1200);
const visible = await b.eval(`(() => { const n = document.querySelector('nav[aria-label="Defender views"]'); const a = n.querySelector('[aria-current="page"]'); const nr = n.getBoundingClientRect(), ar = a.getBoundingClientRect(); return ar.left >= nr.left - 1 && ar.right <= nr.right + 1; })()`);
check(visible, 'at 1100 px the active tab (Vaccination & Metrics) is scrolled into view');

await b.close();
console.log(`\nUI RESULT: ${pass} passed, ${fail} failed`);
if (fail) console.log('Failed:\n  ' + failures.join('\n  '));
process.exit(fail ? 1 : 0);
