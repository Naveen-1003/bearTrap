// Unit tests for frontend/src/lib/caseStory.js (pure logic). Run: node scripts/tests/ui_case_story.test.mjs
import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const lib = await import(pathToFileURL(path.resolve(here, '../../frontend/src/lib/caseStory.js')).href);
const { redactText, redactEvent, redactDeep, splitRedacted, caseNumber, buildNarrative, buildRecommendations, summarizeDuration, REDACT_RUN } = lib;

let pass = 0;
let fail = 0;
function t(name, fn) {
  try {
    fn();
    pass += 1;
    console.log(`PASS ${name}`);
  } catch (e) {
    fail += 1;
    console.log(`FAIL ${name}\n     ${e.message.split('\n').join('\n     ')}`);
  }
}

const hidden = (input, secret) => {
  const out = redactText(input);
  assert.ok(!out.includes(secret), `secret leaked: ${out}`);
  assert.ok(out.includes('█'), `no bar in: ${out}`);
  return out;
};

// ---- redaction
t('PGPASSWORD=...', () => hidden('PGPASSWORD=s3cr3tPass psql -h db', 's3cr3tPass'));
t('password= and password:', () => {
  hidden('login password=Hunter2xyz now', 'Hunter2xyz');
  hidden('Password: Hunter2xyz', 'Hunter2xyz');
});
t('quoted values', () => hidden(`mysql --password="my secret pw" -u root`, 'my secret pw'));
t('token= and api_key=', () => {
  hidden('curl "http://x/?token=abcDEF123456"', 'abcDEF123456');
  hidden('API_KEY=zzTopSecret99', 'zzTopSecret99');
});
t('DB_PASS= (env style)', () => hidden('DB_PASS=correct-horse-battery', 'correct-horse-battery'));
t('--password value (space)', () => hidden('tool --password swordfish123 run', 'swordfish123'));
t('mysql -pSECRET', () => {
  const o = hidden('mysql -u root -pRootPw99 -h 10.0.0.5', 'RootPw99');
  assert.ok(o.includes('-h 10.0.0.5'));
});
t('sshpass -p secret', () => hidden('sshpass -p hunter22 ssh a@b', 'hunter22'));
t('Bearer token', () => hidden('curl -H "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc123" x', 'eyJhbGciOiJIUzI1NiJ9'));
t('url credentials', () => {
  const o = hidden('git clone https://bob:p4ssw0rdZ@git.example.com/r.git', 'p4ssw0rdZ');
  assert.ok(o.includes('bob:') && o.includes('@git.example.com'));
});
t('long random token and AWS key', () => {
  hidden('echo Zx9Qw3Rt7Yu1Io5Pa2Sd4Fg6Hj8Kl0Mn3Bv5Cx7', 'Zx9Qw3Rt7Yu1Io5Pa2Sd4Fg6Hj8Kl0Mn3Bv5Cx7');
  hidden('AKIAIOSFODNN7EXAMPLE', 'AKIAIOSFODNN7EXAMPLE');
});
t('login attempt password part', () => {
  const e = redactEvent({ type: 'LOGIN_ATTEMPT', input: 'admin:admin123', response: '401' });
  assert.equal(e.input, `admin:${REDACT_RUN}`);
});
t('non-secrets untouched', () => {
  const samples = [
    'whoami',
    'ls -la /opt/backups',
    'find . -name x -print',
    'cat /etc/passwd',
    'select * from payroll limit 5;',
    "admin' OR 1=1 --",
    'GET /api/v1/files/../../etc/passwd',
    'psql -h 10.24.8.14 -U svc_payroll fincore_prod',
    'sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'echo bypass=1 done',
    'sudo useradd -m -s /bin/bash sysbackup',
    'Bearer authentication is used',
  ];
  for (const s of samples) assert.equal(redactText(s), s, `changed: ${s} -> ${redactText(s)}`);
});
t('redaction is fixed width (length not leaked) and never lengthens real secrets', () => {
  const a = redactText('PASSWORD=abcdefghij');
  const b = redactText('PASSWORD=abcdefghijklmnopqrstuvwxyz0123456789');
  assert.equal(a, b);
  assert.ok(a.length <= 'PASSWORD=abcdefghij'.length);
  assert.equal(redactText('token=x'), `token=${REDACT_RUN}`);
});
t('redaction is idempotent and handles null/non-strings', () => {
  const once = redactText('PGPASSWORD=abc12345 psql');
  assert.equal(redactText(once), once);
  assert.equal(redactText(null), '');
  assert.equal(redactText(undefined), '');
  assert.equal(redactText(42), '42');
});
t('splitRedacted yields bar segments', () => {
  const segs = splitRedacted(redactText('DB_PASS=hunter2hunter2 ok'));
  assert.ok(segs.some((x) => x.redacted));
  assert.equal(segs.map((x) => x.text).join(''), redactText('DB_PASS=hunter2hunter2 ok'));
});
t('redactEvent redacts response, keeps other fields, does not mutate', () => {
  const ev = { id: 3, type: 'SHELL_CMD', input: 'export TOKEN=abcd1234efgh', response: 'DB_PASS=letmein12345', mitre_id: 'T1552' };
  const r = redactEvent(ev);
  assert.ok(!r.input.includes('abcd1234efgh') && !r.response.includes('letmein12345'));
  assert.equal(r.id, 3);
  assert.equal(r.mitre_id, 'T1552');
  assert.ok(ev.input.includes('abcd1234efgh'));
});
t('redactDeep covers nested strings and secret keys', () => {
  const o = redactDeep({ a: [{ input: 'password=topsecret1' }], canaries: [{ secret: 'AKIAxxxx', filename: 'f' }] });
  const s = JSON.stringify(o);
  assert.ok(!s.includes('topsecret1') && !s.includes('AKIAxxxx'));
  assert.equal(o.canaries[0].filename, 'f');
});

// ---- case number and duration
t('case number format', () => {
  const n = caseNumber({ id: '11111111-1111-4111-8111-111111111111', started_at: '2026-03-04T10:00:00Z' });
  assert.equal(n, 'BT-2026-111111');
  assert.match(caseNumber({ id: 'abcdef12-0000', started_at: '2025-12-31T23:59:59Z' }), /^BT-2025-ABCDEF$/);
  assert.match(caseNumber({}), /^BT-\d{4}-[0-9A-F]{6}$/);
  assert.match(caseNumber(null), /^BT-\d{4}-[0-9A-F]{6}$/);
});
t('summarizeDuration', () => {
  assert.equal(summarizeDuration(0), '0 seconds');
  assert.equal(summarizeDuration(42000), '42 s');
  assert.equal(summarizeDuration(192000), '3 min 12 s');
  assert.equal(summarizeDuration(3900000), '1 h 05 min');
  assert.equal(summarizeDuration(NaN), 'unknown');
  assert.equal(summarizeDuration(null), 'unknown');
  assert.equal(summarizeDuration(-5), 'unknown');
});

// ---- narrative
const rich = {
  session: { id: '11111111-1111-4111-8111-111111111111', ip: '203.0.113.45', surface: 'TERMINAL', started_at: '2026-03-04T10:00:00Z', last_active_at: '2026-03-04T10:25:00Z', user_agent: 'Mozilla/5.0 Firefox', visits: 2, depth: 63, blocked: false, end_reason: null },
  profile: { actor: 'HUMAN_OPERATOR', confidence: 87, reason: 'human think-time cadence; 2 command typo(s)' },
  verdict: 'MALICIOUS',
  milestones: [
    { kind: 'LOGIN_BYPASS', detail: 'SQL injection', points: 10, created_at: '2026-03-04T10:01:00Z' },
    { kind: 'CRED_FOUND', detail: '/opt/backups/.env.bak', points: 8, created_at: '2026-03-04T10:05:00Z' },
  ],
  events: [
    { id: 1, type: 'LOGIN_ATTEMPT', input: "admin' OR 1=1 --", created_at: '2026-03-04T10:01:00Z', mitre_id: 'T1190', mitre_name: 'Exploit Public-Facing Application', delay_ms: 0 },
    { id: 2, type: 'SHELL_CMD', input: 'PGPASSWORD=hunter2hunter2 psql -h 10.24.8.14 -U svc_payroll db', created_at: '2026-03-04T10:10:00Z', mitre_id: 'T1078', mitre_name: 'Valid Accounts', delay_ms: 1900 },
    { id: 3, type: 'PERSISTENCE', input: 'sudo useradd sysbackup', created_at: '2026-03-04T10:20:00Z', mitre_id: null, delay_ms: 300 },
  ],
  canaries: [
    { kind: 'CREDENTIAL', filename: 'DB_PASS (svc_payroll)', placement: '/opt/backups/.env.bak', triggered: true, secret: 'SUPERSECRETVALUE1' },
    { kind: 'FILE', filename: 'Q4.html', placement: '/opt/Q4.html', triggered: false },
  ],
  rules: [{ id: 7, attack: 'SQLI', status: 'PENDING' }, { id: 8, attack: 'PATH_TRAVERSAL', status: 'APPLIED' }],
  mitre: [{ id: 'T1190', name: 'Exploit Public-Facing Application', count: 1 }, { id: 'T1078', name: 'Valid Accounts', count: 1 }],
};
const BAD = /\bundefined\b|\bNaN\b|\bnull\b|\[object/;
const allText = (xs) => xs.join('\n');

t('rich narrative: facts present, secret not', () => {
  const p = buildNarrative(rich);
  const txt = allText(p);
  assert.ok(p.length >= 4 && p.length <= 8, `paragraphs: ${p.length}`);
  assert.ok(txt.includes('203.0.113.45') && txt.includes('human operator') && txt.includes('87%'));
  assert.ok(txt.includes('DB_PASS (svc_payroll)'));
  assert.ok(txt.includes('2.2 s') || txt.includes('2 s'), 'dwell time');
  assert.ok(!txt.includes('hunter2hunter2') && !txt.includes('SUPERSECRETVALUE1'));
  assert.ok(txt.includes('PENDING'.toLowerCase()));
  assert.ok(!BAD.test(txt), txt);
});
t('thin narrative says so, no invented facts', () => {
  const p = buildNarrative({ session: { id: 'aaaaaa', ip: '192.0.2.88', surface: 'ADMIN_PORTAL', started_at: '2026-03-04T10:00:00Z' }, events: [{ id: 1, type: 'HTTP_PROBE', input: 'GET /', created_at: '2026-03-04T10:00:01Z' }], profile: { actor: 'UNKNOWN', confidence: 24 } });
  const txt = allText(p);
  assert.ok(/thin/i.test(txt));
  assert.ok(!/canary|MITRE|blocked/i.test(txt.replace('has not been ended', '')), txt);
  assert.ok(!BAD.test(txt), txt);
});
t('zero events and empty input', () => {
  const p = buildNarrative({ session: { id: 'abc', ip: '1.2.3.4' }, events: [] });
  assert.ok(/No events/.test(allText(p)));
  assert.ok(!BAD.test(allText(p)));
  const q = buildNarrative({});
  assert.ok(Array.isArray(q) && q.length > 0 && !BAD.test(allText(q)));
  assert.ok(Array.isArray(buildNarrative()));
});
t('garbage fields do not produce NaN/undefined', () => {
  const p = buildNarrative({
    session: { id: 'x', started_at: 'not a date', last_active_at: 'nope', depth: 'abc', visits: 'z' },
    profile: { actor: 'HUMAN_OPERATOR', confidence: 'high' },
    events: [{ id: 1, type: 'SHELL_CMD', input: null, delay_ms: 'abc' }, null],
    milestones: [{ kind: null, points: 'x' }],
    canaries: [{ triggered: true }],
    rules: [{ id: 1 }],
    mitre: [{ id: 'T1', count: 'q' }],
  });
  assert.ok(!BAD.test(allText(p)), allText(p));
});
t('blocked and ended state is stated', () => {
  const txt = allText(buildNarrative({ session: { id: 'a', ip: '9.9.9.9', blocked: true, end_reason: 'DEFENDER' }, events: [] }));
  assert.ok(/blocked/.test(txt) && /defender/.test(txt));
});

// ---- recommendations
t('recommendations reference only existing data', () => {
  const r = buildRecommendations(rich);
  const txt = allText(r);
  assert.ok(txt.includes('DB_PASS (svc_payroll)'));
  assert.ok(txt.includes('rule #7') && !txt.includes('rule #8'));
  assert.ok(txt.includes('10.24.8.14'));
  assert.ok(txt.includes('svc_payroll'));
  assert.ok(/persistence/i.test(txt));
  assert.ok(txt.includes('Consider blocking 203.0.113.45'));
  assert.ok(!txt.includes('hunter2hunter2') && !txt.includes('SUPERSECRETVALUE1'));
  assert.ok(!BAD.test(txt), txt);
});
t('recommendations for empty data: one neutral line, nothing invented', () => {
  const r = buildRecommendations({ session: { id: 'a' }, events: [] });
  assert.equal(r.length, 1);
  assert.ok(!/rotate|rule #|blocking|host/i.test(r[0]));
  assert.ok(Array.isArray(buildRecommendations()));
});
t('blocked session: no "consider blocking"', () => {
  const r = allText(buildRecommendations({ session: { id: 'a', ip: '1.1.1.1', blocked: true }, verdict: 'MALICIOUS', events: [] }));
  assert.ok(!/Consider blocking/.test(r) && /Confirm the block/.test(r));
});

// ---- review fixes: performance (ReDoS), more redaction patterns, deep redaction, malformed data
const timeIt = (fn) => {
  const t0 = performance.now();
  const r = fn();
  return [performance.now() - t0, r];
};
const adversarial = {
  'a-a-a-': 'a-'.repeat(100000),
  'a.a.a.': 'a.'.repeat(100000),
  '-p-p-p': '-p'.repeat(100000),
  'aa.aa.x': 'aa.'.repeat(66000) + 'x',
  quotes_dq: '"'.repeat(200000),
  quotes_sq: "'".repeat(200000),
  quotes_mixed: `pass='"`.repeat(40000),
  equals: '='.repeat(100000),
  'pass=xxx': 'pass=' + 'x'.repeat(200000),
  'password: x': 'password: ' + 'x '.repeat(100000),
  'mysql -p': 'mysql ' + '-p'.repeat(100000),
  'token=token=': 'token='.repeat(40000),
  'a:b@://': 'http://a:'.repeat(30000),
  'A-A-A- long run': 'A'.repeat(200000),
  'json keys': '{"password":'.repeat(20000),
  'Bearer': 'Bearer '.repeat(30000),
  'authorization': 'authorization: '.repeat(14000),
  'redis': 'redis-cli ' + ' -a'.repeat(100000),
  'chpasswd': 'a:'.repeat(50000) + 'chpasswd',
  'login': 'POST /api/v1/auth/login user=x pass=' + 'y'.repeat(200000),
};
for (const [name, input] of Object.entries(adversarial)) {
  t(`perf: 200KB adversarial input "${name}" redacts in < 100 ms`, () => {
    const [ms, out] = timeIt(() => redactText(input));
    assert.ok(ms < 100, `took ${ms.toFixed(0)} ms`);
    assert.ok(out.length <= 2100, `output not capped: ${out.length}`);
  });
}
t('perf: redactEvent and redactDeep on a 200KB event stay fast', () => {
  const ev = { type: 'LOGIN_ATTEMPT', input: 'a:'.repeat(100000), response: 'x-'.repeat(100000) };
  const [ms, out] = timeIt(() => redactDeep(redactEvent(ev)));
  assert.ok(ms < 150, `took ${ms.toFixed(0)} ms`);
  assert.ok(out.input.length < 2100 && out.response.length < 2100);
});
t('perf: narrative helpers on huge inputs are fast', () => {
  const big = 'a-'.repeat(100000);
  const [ms] = timeIt(() => {
    buildNarrative({ session: { id: 'a', user_agent: big }, events: [{ id: 1, type: 'SHELL_CMD', input: big }, { id: 2, type: 'SHELL_CMD', input: big }] });
    buildRecommendations({ session: { id: 'a' }, events: [{ id: 1, type: 'CRED_USE', input: '-u' + big }] });
  });
  assert.ok(ms < 300, `took ${ms.toFixed(0)} ms`);
});
t('long input is cut with a visible marker and stays idempotent', () => {
  const o = redactText('x'.repeat(5000));
  assert.ok(o.endsWith('...[truncated]') && o.length === 2000 + '...[truncated]'.length);
  assert.equal(redactText(o), o);
});

t('portal login line: everything after pass= is redacted', () => {
  const base = 'POST /api/v1/auth/login user=admin pass=';
  for (const pw of ['pa ss word', 'ab;cd', 'ab&cd', "it's", 'a"b', 'x|y', "'; DROP TABLE x;--", 'tail words here']) {
    const o = redactText(base + pw);
    assert.equal(o, base + REDACT_RUN, `${pw} -> ${o}`);
    const e = redactEvent({ type: 'LOGIN_ATTEMPT', input: base + pw });
    assert.equal(e.input, base + REDACT_RUN);
  }
  assert.equal(redactText('POST /api/v1/auth/login user=admin pass=x'), 'POST /api/v1/auth/login user=admin pass=' + REDACT_RUN);
});
t('generic key=value: quoted values with spaces, unclosed quotes run to the end', () => {
  hidden(`password="my secret pw" next`, 'my secret pw');
  assert.ok(redactText(`password="my secret pw" next`).endsWith(' next'));
  hidden(`pass='two words' x`, 'two words');
  assert.ok(!redactText(`pass='; DROP TABLE x;--`).includes('DROP'));
  assert.ok(!redactText(`password="unclosed value here`).includes('value'));
  for (const v of ['ab;cd', 'ab&cd', "it's", 'a"b', 'x|y']) assert.ok(!redactText(`pass=${v}`).includes(v.slice(-2)), v);
});
t('JSON bodies', () => {
  for (const k of ['password', 'pass', 'passwd', 'pwd', 'secret', 'token', 'api_key', 'apikey', 'authorization', 'credential', 'pw']) {
    hidden(`{"${k}":"hunter2xx"}`, 'hunter2xx');
    hidden(`{"${k}": "hunter2xx", "u": 1}`, 'hunter2xx');
    hidden(`{'${k}': 'hunter2xx'}`, 'hunter2xx');
  }
  const o = redactText('{"user":"admin","password":"hunter2xx","n":3}');
  assert.ok(o.includes('"user":"admin"') && o.includes('"n":3'));
  hidden('{"password": 12345678}', '12345678');
});
t('Authorization headers: Bearer (any value), Basic, bare', () => {
  hidden('Authorization: Bearer abc', 'abc');
  hidden('authorization: bearer shortvalue', 'shortvalue');
  hidden('Authorization: Basic YWRtaW46aHVudGVyMg==', 'YWRtaW46aHVudGVyMg');
  hidden('-H "Authorization: Bearer onlyletters"', 'onlyletters');
  hidden('Authorization: sometoken', 'sometoken');
});
t('curl -u, --user, redis-cli -a, smbclient -U user%pw, chpasswd', () => {
  const a = hidden('curl -u admin:hunter2xx http://x', 'hunter2xx');
  assert.ok(a.includes('admin:'));
  hidden('curl --user a:hunter2xx x', 'hunter2xx');
  hidden('redis-cli -h 10.0.0.2 -a hunter2xx ping', 'hunter2xx');
  const s = hidden('smbclient //10.0.0.9/share -U svc%hunter2xx', 'hunter2xx');
  assert.ok(s.includes('-U svc%'));
  const c = hidden('echo "root:hunter2xx" | chpasswd', 'hunter2xx');
  assert.ok(c.includes('| chpasswd'));
});
t('key names that merely contain pass/pwd/secret/token/key', () => {
  hidden('DBPASS=abc12345', 'abc12345');
  hidden('pwd=hunter2xx', 'hunter2xx');
  hidden('MYSQL_PWD=hunter2xx', 'hunter2xx');
  hidden('x_client_secret_v2=hunter2xx', 'hunter2xx');
  hidden('GITHUB_TOKEN=hunter2xx', 'hunter2xx');
  hidden('db-api-key: hunter2xx', 'hunter2xx');
  hidden('pw=hunter2xx', 'hunter2xx');
});
t("mysql -p'quoted secret' redacted whole; mysql -p Secret (space) left alone", () => {
  hidden(`mysql -u root -p'pw secret' db`, 'secret');
  assert.ok(!redactText(`mysql -p'pw secret' db`).includes("'"));
  assert.equal(redactText('mysql -p Secret123 db'), 'mysql -p Secret123 db');
});
t('zero-width characters inside a key do not hide the secret', () => {
  hidden('pass​word=hunter2xx', 'hunter2xx');
});
t('ordinary commands, hashes and IPs stay untouched (extended)', () => {
  const samples = [
    'ls -la /opt/backups',
    'psql -h 10.24.8.14 -U svc_payroll fincore_prod',
    'ping 203.0.113.45',
    'cat /etc/passwd: Permission denied',
    'echo bypass=1',
    'whoami',
    'sudo -l',
    'mysql -u root -h 10.0.0.5 -e "select 1"',
    'curl -H "Accept: application/json" http://10.0.0.1/health',
    'find / -name "*.key" -type f',
    'md5 d41d8cd98f00b204e9800998ecf8427e',
    '{"user":"admin","count":3}',
    'GET /api/v1/console/overview',
    'ssh -i key.pem user@10.0.0.4',
    'passed=3 failed=0',
  ];
  for (const x of samples) assert.equal(redactText(x), x, `changed: ${x} -> ${redactText(x)}`);
});
t('idempotent over all new patterns', () => {
  const xs = [
    'POST /api/v1/auth/login user=a pass=b c',
    '{"password":"hunter2xx"}',
    'Authorization: Bearer abc',
    'curl -u a:hunter2xx x',
    "mysql -p'pw secret'",
    "pass='; DROP",
    'echo "root:hunter2xx" | chpasswd',
    'smbclient -U a%hunter2xx',
  ];
  for (const x of xs) {
    const once = redactText(x);
    assert.equal(redactText(once), once, x);
  }
});

t('legacy LOGIN_ATTEMPT user:pw: everything after the first colon', () => {
  for (const [inp, user] of [['a b:pw1234', 'a b'], [':pw1234', ''], [`${'u'.repeat(100)}:pw1234`, 'u'.repeat(100)], ['admin:p:w:1234', 'admin']]) {
    const e = redactEvent({ type: 'LOGIN_ATTEMPT', input: inp });
    assert.ok(!e.input.includes('pw1234') && !e.input.includes('w:1234'), e.input);
    assert.ok(e.input.endsWith(`:${REDACT_RUN}`));
    assert.ok(e.input.startsWith(user.slice(0, 50)));
  }
  assert.equal(redactEvent({ type: 'LOGIN_ATTEMPT', input: "admin' OR 1=1 --" }).input, "admin' OR 1=1 --");
});

t('redactDeep: secret keys blank whatever the value type', () => {
  const o = redactDeep({ password: { a: 'hunter2' }, token: ['abc'], pw: 123, credential: { x: 1 }, key: 'k', secret: true, api_key: 5, authorization: 'x', n: 5, name: 'ok', empty: '', nil: null });
  for (const k of ['password', 'token', 'pw', 'credential', 'key', 'secret', 'api_key', 'authorization']) assert.equal(o[k], REDACT_RUN, k);
  assert.equal(o.n, 5);
  assert.equal(o.name, 'ok');
  assert.equal(o.nil, null);
  assert.ok(!JSON.stringify(o).includes('hunter2'));
  const deep = {};
  let cur = deep;
  for (let i = 0; i < 50; i++) cur = cur.x = {};
  assert.ok(JSON.stringify(redactDeep(deep)).length < 1000);
});

t('malformed lists and scalars do not throw or print [object Object]', () => {
  const txt = allText(
    buildNarrative({
      session: { id: 'x', ip: { a: 1 }, user_agent: ['q'], surface: {}, end_reason: {}, started_at: '2026-01-01T00:00:00Z' },
      profile: 'nope',
      verdict: { v: 1 },
      milestones: 'nope',
      events: { not: 'array' },
      canaries: { a: 1 },
      rules: 7,
      mitre: 'x',
    }).concat(buildRecommendations({ session: { ip: {} }, verdict: {}, milestones: 3, events: 'x', canaries: 'y', rules: {} })),
  );
  assert.ok(!BAD.test(txt) && !/\[object/i.test(txt), txt);
  assert.ok(Array.isArray(buildNarrative({ events: [[], 5, 'x', null], canaries: [[1], { id: {}, triggered: true }] })));
});

t('a value longer than any regex bound is redacted to its end (no tail leaks)', () => {
  const longRun = /([A-Za-z0-9])\1{20}/;
  for (const input of [
    'pass=' + 'x'.repeat(100000),
    'PGPASSWORD=' + 'y'.repeat(5000) + ' psql -h 10.0.0.1',
    'Authorization: Bearer ' + 'z'.repeat(5000),
    '{"password":"' + 'q'.repeat(5000) + '"}',
    'POST /api/v1/auth/login user=admin pass=' + 'w'.repeat(3000),
  ]) {
    const out = redactText(input);
    assert.ok(!longRun.test(out), `tail leaked: ${out.slice(0, 80)}`);
  }
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
