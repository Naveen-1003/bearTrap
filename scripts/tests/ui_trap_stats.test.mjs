// Plain Node test for frontend/src/lib/trapStats.js:  node scripts/tests/ui_trap_stats.test.mjs
import assert from 'node:assert/strict';
import { formatDwell, stageOf, groupByStage, headline, summarize } from '../../frontend/src/lib/trapStats.js';

let pass = 0;
let fail = 0;
function t(name, fn) {
  try { fn(); pass++; console.log('PASS', name); } catch (e) { fail++; console.log('FAIL', name, '-', e.message); }
}
const ms = (...kinds) => kinds.map((kind) => ({ kind, detail: '', points: 1 }));
const sess = (id, o = {}) => ({ id, surface: 'ADMIN_PORTAL', actor: 'UNKNOWN', blocked: false, end_reason: null, ...o });

t('formatDwell zero and bad input', () => {
  for (const v of [0, null, undefined, NaN, -5, 'x', 400]) assert.equal(formatDwell(v), '0 s');
});
t('formatDwell seconds/minutes/hours', () => {
  assert.equal(formatDwell(18000), '18 s');
  assert.equal(formatDwell(59600), '1 min');
  assert.equal(formatDwell(60000), '1 min');
  assert.equal(formatDwell(252000), '4 min 12 s');
  assert.equal(formatDwell(3600000), '1 h');
  assert.equal(formatDwell(7500000), '2 h 5 min');
  assert.equal(formatDwell(1e12).includes('NaN'), false);
});
t('stageOf rules', () => {
  assert.equal(stageOf(sess('a'), undefined), 'entry');
  assert.equal(stageOf(sess('a'), []), 'entry');
  assert.equal(stageOf(sess('a'), ms('LOGIN_BYPASS')), 'shell');
  assert.equal(stageOf(sess('a', { surface: 'TERMINAL' }), []), 'shell');
  assert.equal(stageOf(sess('a', { surface: 'TERMINAL' }), ms('LOGIN_BYPASS')), 'shell');
  for (const k of ['BACKUP_FOUND', 'CRED_FOUND', 'SENSITIVE_READ', 'BAIT_OPENED', 'CRED_USED', 'HOST_REACHED', 'PERSISTENCE', 'PRIV_ESC']) {
    assert.equal(stageOf(sess('a'), ms('LOGIN_BYPASS', k)), 'bait', k);
  }
  assert.equal(stageOf(null, null), 'entry');
});
t('groupByStage empty/null', () => {
  for (const g of [groupByStage(null, null), groupByStage([], {}), groupByStage(undefined, undefined)]) {
    for (const k of ['entry', 'shell', 'bait', 'tripwire']) {
      assert.equal(g[k].total, 0);
      assert.deepEqual(g[k].shown, []);
      assert.equal(g[k].overflow, 0);
    }
  }
});
t('groupByStage counts, codes, tripwire empty', () => {
  const s = [
    sess('h', { surface: 'TERMINAL', actor: 'HUMAN_OPERATOR' }),
    sess('b', { actor: 'AUTOMATED_BOT' }),
    sess('u'),
    sess('x', { actor: 'AUTOMATED_BOT', blocked: true }),
  ];
  const g = groupByStage(s, { h: ms('LOGIN_BYPASS', 'CRED_FOUND'), b: ms('LOGIN_BYPASS') });
  assert.equal(g.bait.total, 1);
  assert.equal(g.bait.humans, 1);
  assert.equal(g.shell.bots, 1);
  assert.equal(g.entry.total, 2);
  assert.equal(g.entry.unknown, 1);
  assert.equal(g.entry.bots, 1);
  assert.equal(g.tripwire.total, 0);
  assert.equal(g.entry.shown[0].id, 'u');
  assert.equal(g.entry.shown[1].muted, true);
  assert.equal(g.entry.shown[1].code, 'BOT');
});
t('blocked and ended are muted, live first', () => {
  const s = [
    sess('e1', { end_reason: 'IDLE' }), sess('e2', { ended_at: '2026-01-01' }), sess('e3', { blocked: true }), sess('live'),
  ];
  const g = groupByStage(s, {});
  assert.equal(g.entry.shown[0].id, 'live');
  assert.equal(g.entry.shown[0].muted, false);
  assert.equal(g.entry.shown.slice(1).every((x) => x.muted), true);
});
t('overflow counting', () => {
  const s = Array.from({ length: 10 }, (_, i) => sess('s' + i));
  const g = groupByStage(s, {});
  assert.equal(g.entry.total, 10);
  assert.equal(g.entry.shown.length, 6);
  assert.equal(g.entry.overflow, 4);
  const g6 = groupByStage(s.slice(0, 6), {});
  assert.equal(g6.entry.overflow, 0);
});
t('overflow drops muted first', () => {
  const s = [...Array.from({ length: 6 }, (_, i) => sess('m' + i, { blocked: true })), sess('live')];
  const g = groupByStage(s, {});
  assert.equal(g.entry.shown[0].id, 'live');
  assert.equal(g.entry.overflow, 1);
});
t('headline null/empty/partial', () => {
  for (const m of [null, undefined, {}, { events: null }, { events: { added_dwell_ms: 'abc' }, rules: {} }]) {
    const h = headline(m);
    assert.equal(h.dwellText, '0 s');
    assert.equal(h.canaryHits, 0);
    assert.equal(h.rulesApplied, 0);
    assert.equal(JSON.stringify(h).includes('null'), false);
  }
});
t('headline full', () => {
  const h = headline({
    events: { added_dwell_ms: 252000, mitre_coverage_pct: 83.4, mitre_tagged: 10, shell_cache: 7, shell_llm: 3, shell_cache_hit_pct: 70 },
    rules: { applied_rules: 2, pending_rules: 1 },
    canaries: { total_canary_hits: 4, triggered_canaries: 2, total_canaries: 5 },
  });
  assert.equal(h.dwellText, '4 min 12 s');
  assert.equal(h.techniquePct, 83);
  assert.equal(h.canaryHits, 4);
  assert.equal(h.rulesPending, 1);
  assert.equal(h.cache, 7);
  assert.equal(h.llm, 3);
});
t('summarize has no NaN/undefined', () => {
  for (const [s, m, k] of [[null, null, null], [[sess('a')], {}, {}]]) {
    const txt = summarize(s, m, k);
    assert.equal(/NaN|undefined|null/.test(txt), false);
  }
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
