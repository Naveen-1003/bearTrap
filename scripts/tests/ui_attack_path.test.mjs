// Unit tests for frontend/src/lib/attackPath.js (pure logic). Run: node scripts/tests/ui_attack_path.test.mjs
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const mod = await import(pathToFileURL(path.resolve(here, '../../frontend/src/lib/attackPath.js')).href);
const { NODES, EDGES, buildAttackPath } = mod;

let pass = 0;
let fail = 0;
function test(name, fn) {
  try { fn(); pass += 1; console.log(`PASS ${name}`); } catch (e) { fail += 1; console.log(`FAIL ${name}\n     ${e.message.split('\n')[0]}`); }
}
const node = (r, id) => r.nodes.find((n) => n.id === id);
const reachedIds = (r) => r.nodes.filter((n) => n.reached).map((n) => n.id);
const ms = (kind, detail, points, created_at) => ({ kind, detail, points, created_at });
const T = (s) => new Date(Date.UTC(2026, 0, 1, 12, 0, s)).toISOString();

const FULL = [
  ms('LOGIN_BYPASS', 'sqli', 10, T(1)), ms('BACKUP_FOUND', '/opt/backups', 10, T(2)), ms('CRED_FOUND', '.env.bak', 8, T(3)),
  ms('SENSITIVE_READ', 'readme_temp.txt', 3, T(4)), ms('BAIT_OPENED', 'Q4_payroll_backup.html', 10, T(5)),
  ms('CRED_USED', 'psql', 12, T(6)), ms('HOST_REACHED', '10.24.8.14', 12, T(7)), ms('PERSISTENCE', 'useradd', 15, T(8)),
  ms('PRIV_ESC', 'sudo -i', 12, T(9)),
];

test('static shape: 9 nodes, three zones, edges reference real nodes', () => {
  assert.equal(NODES.length, 9);
  assert.deepEqual([...new Set(NODES.map((n) => n.zone))].sort(), ['db', 'portal', 'server']);
  const ids = new Set(NODES.map((n) => n.id));
  assert.equal(ids.size, 9);
  for (const e of EDGES) { assert.ok(ids.has(e.from) && ids.has(e.to), e.id); }
  assert.deepEqual(new Set(NODES.map((n) => n.kind)).size, 9);
});

test('empty input: nothing reached, no furthest, no crash', () => {
  for (const arg of [undefined, {}, { milestones: [], events: [], canaries: [], rules: [] }, { milestones: null, events: 'x', canaries: 5, rules: {} }]) {
    const r = buildAttackPath(arg);
    assert.equal(r.nodes.length, 9);
    assert.equal(r.furthestNode, null);
    assert.equal(r.totals.reached, 0);
    assert.equal(r.totals.points, 0);
    assert.ok(r.edges.every((e) => !e.active));
  }
});

test('full chain: all reached, points and times carried, furthest = deepest', () => {
  const r = buildAttackPath({ milestones: FULL });
  assert.equal(r.totals.reached, 9);
  assert.equal(r.totals.points, 92);
  assert.equal(r.furthestNode.id, 'root');
  assert.equal(node(r, 'cred').points, 8);
  assert.equal(node(r, 'cred').at, T(3));
  assert.equal(node(r, 'cred').detail, '.env.bak');
  assert.ok(r.edges.every((e) => e.active));
});

test('partial chain: only milestone nodes are reached; edges active only when both ends reached', () => {
  const r = buildAttackPath({ milestones: [FULL[0], FULL[1], FULL[5]] }); // login, backup, credused (cred missing)
  assert.deepEqual(reachedIds(r).sort(), ['backup', 'credused', 'login']);
  const active = r.edges.filter((e) => e.active).map((e) => e.id);
  assert.deepEqual(active, ['login>backup']);
  assert.equal(r.furthestNode.id, 'credused');
  for (const e of r.edges) assert.equal(e.active, node(r, e.from).reached && node(r, e.to).reached);
});

test('duplicates: same kind collapses to the earliest, points not double counted', () => {
  const r = buildAttackPath({
    milestones: [ms('CRED_FOUND', 'second', 8, T(9)), ms('CRED_FOUND', 'first', 8, T(3)), ms('CRED_FOUND', 'first', 8, T(3))],
    events: [{ id: 7, type: 'SHELL_CMD', input: 'cat /opt/backups/.env.bak', created_at: T(3) }, { id: 7, type: 'SHELL_CMD', input: 'cat /opt/backups/.env.bak', created_at: T(3) }],
  });
  const n = node(r, 'cred');
  assert.equal(n.detail, 'first');
  assert.equal(n.at, T(3));
  assert.equal(n.occurrences, 3);
  assert.equal(r.totals.points, 8);
  assert.equal(n.evidenceEvents.length, 1);
});

test('canary-only session: a fired canary reaches its node and sets a tripwire; an armed one does not', () => {
  const r = buildAttackPath({
    canaries: [
      { id: 'a', kind: 'FILE', filename: 'Q4_payroll_backup.html', placement: 'portal:/opt/backups/Q4_payroll_backup.html', triggered: true, hit_count: 2, hit_at: T(5) },
      { id: 'b', kind: 'CREDENTIAL', filename: 'DB_PASS', placement: '/opt/backups/.env.bak', triggered: false, hit_count: 0 },
    ],
  });
  assert.deepEqual(reachedIds(r), ['bait']);
  assert.equal(node(r, 'bait').reachedBy, 'canary');
  assert.equal(node(r, 'bait').tripwire.count, 2);
  assert.equal(node(r, 'cred').reached, false);
  assert.equal(node(r, 'cred').tripwire, null);
  assert.equal(node(r, 'cred').canaries.length, 1);
  assert.equal(r.totals.tripwiresFired, 1);
  assert.equal(r.furthestNode.id, 'bait');
});

test('canary on a node whose milestone exists: reached once, tripwire added', () => {
  const r = buildAttackPath({
    milestones: [FULL[2]],
    canaries: [{ kind: 'CREDENTIAL', filename: 'DB_PASS (svc)', placement: '/opt/backups/.env.bak', triggered: true, hit_count: 1, hit_at: T(30) }],
  });
  assert.equal(node(r, 'cred').reachedBy, 'milestone');
  assert.equal(node(r, 'cred').at, T(3));
  assert.ok(node(r, 'cred').tripwire);
});

test('unknown milestone kinds are ignored and counted; no crash', () => {
  const r = buildAttackPath({ milestones: [ms('TELEPORT', 'x', 99, T(1)), ms(null, null, null, null), ms('login_bypass', 'lower', 10, T(2))] });
  assert.equal(r.totals.unknownMilestones, 2);
  assert.deepEqual(reachedIds(r), ['login']);
});

test('missing fields: null detail / created_at / points do not crash and do not invent data', () => {
  const r = buildAttackPath({
    milestones: [ms('BACKUP_FOUND', null, null, null), { kind: 'LOGIN_BYPASS' }, null, 'junk'],
    events: [{ type: 'SHELL_CMD' }, { type: 'SHELL_CMD', input: null, created_at: null }, null],
    canaries: [{ triggered: true }, {}],
    rules: [{ attack: null, status: null }, {}],
  });
  assert.equal(node(r, 'backup').reached, true);
  assert.equal(node(r, 'backup').detail, '');
  assert.equal(node(r, 'backup').at, null);
  assert.equal(node(r, 'backup').points, null);
  assert.equal(r.totals.points, 0);
  assert.equal(r.totals.reached, 2); // backup + login only; the unmappable canary reached nothing
});

test('evidence matching: patterns find the right events but never mark a node reached', () => {
  const events = [
    { id: 1, type: 'LOGIN_ATTEMPT', input: "admin' OR 1=1 --", response: '200 OK', created_at: T(1) },
    { id: 2, type: 'LOGIN_ATTEMPT', input: 'admin:wrong', response: '401', created_at: T(2) },
    { id: 3, type: 'SHELL_CMD', input: 'ls -la /opt/backups', created_at: T(3) },
    { id: 4, type: 'SHELL_CMD', input: 'sudo cat /opt/backups/.env.bak', created_at: T(4) },
    { id: 5, type: 'SHELL_CMD', input: 'cat /opt/backups/readme_temp.txt', created_at: T(5) },
    { id: 6, type: 'FILE_DOWNLOAD', input: 'Q4_payroll_backup.html', created_at: T(6) },
    { id: 7, type: 'SHELL_CMD', input: 'psql -h 10.24.8.14 -U svc fincore', created_at: T(7) },
    { id: 8, type: 'SHELL_CMD', input: 'sudo useradd -m sysbackup', created_at: T(8) },
    { id: 9, type: 'SHELL_CMD', input: 'sudo -i', created_at: T(9) },
  ];
  const r = buildAttackPath({ events });
  const ev = (id) => node(r, id).evidenceEvents.map((e) => e.id);
  assert.deepEqual(ev('login'), [1]);
  assert.deepEqual(ev('backup'), [3]);
  assert.deepEqual(ev('cred'), [4]);
  assert.deepEqual(ev('read'), [5]);
  assert.deepEqual(ev('bait'), [6]);
  assert.deepEqual(ev('credused'), [7]);
  assert.deepEqual(ev('host'), [7]);
  assert.deepEqual(ev('persist'), [8]);
  assert.deepEqual(ev('root'), [9]);
  assert.equal(r.totals.reached, 0, 'shell patterns alone must not reach any node');
  assert.equal(r.furthestNode, null);
});

test('CRED_USE and PERSISTENCE events reach their node by themselves; CANARY_HIT event reaches its node', () => {
  const r = buildAttackPath({
    events: [
      { id: 1, type: 'CRED_USE', input: 'psql -h 10.24.8.14', created_at: T(1) },
      { id: 2, type: 'PERSISTENCE', input: 'sudo useradd x', created_at: T(2) },
      { id: 3, type: 'CANARY_HIT', input: 'DB_PASS (svc_payroll) used on psql', created_at: T(3) },
    ],
  });
  assert.deepEqual(reachedIds(r).sort(), ['cred', 'credused', 'persist']);
  assert.equal(node(r, 'credused').reachedBy, 'event');
  assert.equal(node(r, 'cred').reachedBy, 'canary');
  assert.equal(node(r, 'cred').tripwire.count, 1);
  assert.equal(r.furthestNode.id, 'persist');
});

test('CANARY_HIT event plus the canary record counts one hit, not two', () => {
  const r = buildAttackPath({
    events: [{ id: 3, type: 'CANARY_HIT', input: 'DB_PASS used', created_at: T(3) }],
    canaries: [{ kind: 'CREDENTIAL', filename: 'DB_PASS', placement: '/opt/backups/.env.bak', triggered: true, hit_count: 1, hit_at: T(3) }],
  });
  assert.equal(node(r, 'cred').tripwire.count, 1);
});

test('rules: web rules sit on the login node, PENDING wins over APPLIED, others on the furthest node', () => {
  const r = buildAttackPath({
    milestones: [FULL[0], FULL[1]],
    rules: [{ id: 1, attack: 'SQLI', status: 'APPLIED' }, { id: 2, attack: 'PATH_TRAVERSAL', status: 'PENDING' }, { id: 3, attack: 'SSH_BRUTE_ROOT', status: 'APPLIED' }, { id: 4, attack: 'EXFIL', status: 'applied' }],
  });
  assert.equal(node(r, 'login').rule.status, 'PENDING');
  assert.equal(node(r, 'login').rule.count, 3);
  assert.equal(node(r, 'backup').rule.status, 'APPLIED');
  assert.equal(node(r, 'backup').rule.items[0].attack, 'EXFIL');
  assert.equal(r.totals.rulesPending, 1);
  assert.equal(r.totals.rulesApplied, 3);
});

test('ReDoS: 200 KB hostile inputs across a 500-event session finish in under 200 ms', () => {
  const big = [
    'ls '.repeat(66000), 'cd '.repeat(66000), 'sudo '.repeat(40000), 'psql' + ' -h'.repeat(50000), 'a'.repeat(200000),
    ' '.repeat(200000), '.'.repeat(200000), "' ".repeat(100000), 'union ' + ' '.repeat(190000), 'crontab' + ' '.repeat(190000) + 'x',
    'su' + ' '.repeat(190000), 'admin -- ' + ' '.repeat(190000) + 'x', 'or ' + ' '.repeat(190000) + '1 ',
  ];
  const events = [];
  for (let i = 0; i < 500; i += 1) {
    events.push({ id: i, type: i % 3 === 0 ? 'LOGIN_ATTEMPT' : 'SHELL_CMD', input: big[i % big.length], response: big[(i + 4) % big.length], created_at: T(i) });
  }
  const canaries = [{ kind: 'FILE', filename: big[0], placement: big[4], triggered: true, hit_count: 1 }];
  const t0 = performance.now();
  buildAttackPath({ milestones: [{ kind: 'x'.repeat(200000), detail: big[0], points: 1 }], events, canaries, rules: [{ attack: big[1], status: big[2] }] });
  const ms = performance.now() - t0;
  assert.ok(ms < 200, `took ${ms.toFixed(0)} ms`);
});

test('a pattern hidden beyond the 500-char cap is not matched (inputs are capped before matching)', () => {
  const r = buildAttackPath({ events: [{ id: 1, type: 'SHELL_CMD', input: `${'x'.repeat(600)} ls /opt/backups`, created_at: T(1) }] });
  assert.equal(node(r, 'backup').evidenceEvents.length, 0);
  const r2 = buildAttackPath({ events: [{ id: 1, type: 'SHELL_CMD', input: 'ls -la /opt/backups', created_at: T(1) }] });
  assert.equal(node(r2, 'backup').evidenceEvents.length, 1);
});

test('node detail from milestones and canaries is capped at 500 chars', () => {
  const r = buildAttackPath({ milestones: [ms('CRED_FOUND', 'z'.repeat(5000), 8, T(1))] });
  assert.equal(node(r, 'cred').detail.length, 500);
});

test('malformed API shapes never throw: non-array lists, non-string scalars, odd types', () => {
  const weird = [
    { milestones: {}, events: 'x', canaries: 7, rules: 'y' },
    { milestones: [{ kind: 123, detail: { a: 1 }, points: 'NaN', created_at: 5 }], events: [{ id: {}, type: 9, input: 42, response: {}, created_at: {} }], canaries: [{ triggered: 'yes', filename: 5, placement: {}, kind: [] , hit_count: 'many' }], rules: [{ attack: 7, status: {} }] },
    { milestones: [[], [[]]], events: [[], 1, true], canaries: [null, undefined], rules: [false] },
  ];
  for (const w of weird) {
    const r = buildAttackPath(w);
    assert.equal(r.nodes.length, 9);
    assert.equal(r.edges.length, EDGES.length);
    assert.ok(Number.isFinite(r.totals.points));
  }
});

test('inputs are not mutated and results are plain data', () => {
  const input = { milestones: JSON.parse(JSON.stringify(FULL)), events: [{ id: 1, type: 'SHELL_CMD', input: 'ls /opt/backups', created_at: T(1) }] };
  const snap = JSON.stringify(input);
  buildAttackPath(input);
  assert.equal(JSON.stringify(input), snap);
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
