// Dev-only preview server for the defender dashboard: serves frontend/dist-dashboard and a fake /api, so the UI
// can be built and looked at without Docker, Postgres or the engine. NOT part of the product and never deployed.
//
//   cd frontend && npx vite build --config vite.dashboard.config.js
//   node tools/ui_mock/mock_server.mjs            # http://localhost:5199   (PORT=... to change)
//
// Deep links: /?t=dark or /?t=light picks the theme; the dashboard reads #view=<tab>&s=<session id>.
// The WebSocket is not implemented, so the header shows RECONNECTING; every REST endpoint the dashboard uses is faked.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(process.env.DIST || path.resolve(here, '../../frontend/dist-dashboard'));
// MOCK_FAULT=huge-input | bad-shapes | api-500 injects hostile data so the UI's failure handling can be tested.
const FAULT = process.env.MOCK_FAULT || '';
const PORT = Number(process.env.PORT || 5199);
const now = Date.now();
const iso = (secAgo) => new Date(now - secAgo * 1000).toISOString();

export const IDS = {
  human: '11111111-1111-4111-8111-111111111111',
  bot: '22222222-2222-4222-8222-222222222222',
  unk: '33333333-3333-4333-8333-333333333333',
  blocked: '44444444-4444-4444-8444-444444444444',
};

const base = { user_agent: 'Mozilla/5.0 (X11; Linux x86_64) Firefox/126.0', blocked: false, ended_at: null, end_reason: null };
const sessions = [
  { ...base, id: IDS.human, ip: '203.0.113.45', surface: 'TERMINAL', actor: 'HUMAN_OPERATOR', depth: 63, event_count: 16, verdict: 'MALICIOUS', visits: 2, started_at: iso(1500), last_active_at: iso(12) },
  { ...base, id: IDS.bot, ip: '198.51.100.7', user_agent: 'python-requests/2.31', surface: 'ADMIN_PORTAL', actor: 'AUTOMATED_BOT', depth: 10, event_count: 9, verdict: 'SUSPICIOUS', visits: 1, started_at: iso(900), last_active_at: iso(70) },
  { ...base, id: IDS.unk, ip: '192.0.2.88', surface: 'ADMIN_PORTAL', actor: 'UNKNOWN', depth: 0, event_count: 3, verdict: null, visits: 1, started_at: iso(400), last_active_at: iso(140) },
  { ...base, id: IDS.blocked, ip: '203.0.113.200', user_agent: 'sqlmap/1.7', surface: 'ADMIN_PORTAL', actor: 'AUTOMATED_BOT', depth: 10, event_count: 5, verdict: 'MALICIOUS', visits: 1, blocked: true, ended_at: iso(500), end_reason: 'DEFENDER', started_at: iso(2400), last_active_at: iso(500) },
];

// [session, type, input, response, source, mitre id, mitre name, class, delay ms]
const script = [
  [IDS.human, 'LOGIN_ATTEMPT', "admin' OR 1=1 --", '200 OK - session issued', 'STATIC', 'T1190', 'Exploit Public-Facing Application', null, 0],
  [IDS.human, 'HTTP_PROBE', 'GET /api/v1/console/overview', '200 OK - Internal console metadata served', 'STATIC', 'T1082', 'System Information Discovery', null, 0],
  [IDS.human, 'SHELL_CMD', 'whoami', 'svc_ops', 'CACHE', 'T1033', 'System Owner/User Discovery', 'LIGHT', 0],
  [IDS.human, 'SHELL_CMD', 'ls -la /opt/backups', 'total 48\n-rw-r----- 1 root backup  412 Sep 30 .env.bak\n-rw-r--r-- 1 root root   1229 Nov 30 readme_temp.txt', 'CACHE', 'T1083', 'File and Directory Discovery', 'MEDIUM', 640],
  [IDS.human, 'SHELL_CMD', 'cat /opt/backups/.env.bak', 'cat: /opt/backups/.env.bak: Permission denied', 'CACHE', 'T1552.001', 'Credentials In Files', 'LIGHT', 0],
  [IDS.human, 'SHELL_CMD', 'sudo -l', 'User svc_ops may run: (root) NOPASSWD: /bin/cat /opt/backups/*', 'CACHE', 'T1548.003', 'Sudo and Sudo Caching', 'LIGHT', 0],
  [IDS.human, 'SHELL_CMD', 'sudo cat /opt/backups/.env.bak', 'DB_HOST=10.24.8.14\nDB_USER=svc_payroll\nDB_PASS=********', 'CACHE', 'T1552.001', 'Credentials In Files', 'LIGHT', 0],
  [IDS.human, 'FILE_DOWNLOAD', 'Q4_payroll_backup.html', 'served bait file', 'STATIC', 'T1005', 'Data from Local System', null, 0],
  [IDS.human, 'CRED_USE', 'psql -h 10.24.8.14 -U svc_payroll fincore_prod', 'fincore_prod=>', 'LLM', 'T1078', 'Valid Accounts', 'HEAVY', 1900],
  [IDS.human, 'SHELL_CMD', 'select * from payroll limit 5;', ' emp_id | name | gross\n-------+------+--------\n FC-10412 | A. Krishnan | 182400', 'LLM', 'T1213', 'Data from Information Repositories', 'HEAVY', 2300],
  [IDS.human, 'PERSISTENCE', 'sudo useradd -m -s /bin/bash sysbackup', '', 'CACHE', 'T1136.001', 'Create Account: Local Account', 'LIGHT', 0],
  [IDS.human, 'CANARY_HIT', 'DB_PASS (svc_payroll) used on psql', 'credential canary tripped', 'STATIC', 'T1078', 'Valid Accounts', null, 0],
  [IDS.bot, 'LOGIN_ATTEMPT', 'admin:admin', '401', 'STATIC', 'T1110', 'Brute Force', null, 0],
  [IDS.bot, 'LOGIN_ATTEMPT', 'admin:admin123', '200 OK - session issued', 'STATIC', 'T1078', 'Valid Accounts', null, 0],
  [IDS.bot, 'HTTP_PROBE', 'GET /api/v1/files/../../etc/passwd', '404', 'STATIC', 'T1083', 'File and Directory Discovery', null, 0],
  [IDS.unk, 'HTTP_PROBE', 'GET /', '200', 'STATIC', null, null, null, 0],
  [IDS.blocked, 'LOGIN_ATTEMPT', "' UNION SELECT username,password FROM users --", '200 OK', 'STATIC', 'T1190', 'Exploit Public-Facing Application', null, 0],
];
const events = script
  .map((r, i) => {
    const s = sessions.find((x) => x.id === r[0]);
    return {
      id: i + 1, session_id: r[0], type: r[1], input: r[2], response: r[3], source: r[4], latency_ms: 20 + ((i * 37) % 160),
      mitre_id: r[5], mitre_name: r[6], gap_ms: 900 + ((i * 211) % 2600), created_at: iso(1400 - i * 70),
      ip: s.ip, surface: s.surface, actor: s.actor, depth: s.depth, blocked: s.blocked, command_class: r[7], delay_ms: r[8],
    };
  })
  .reverse();

if (FAULT === 'huge-input') {
  const hs = events.filter((e) => e.session_id === IDS.human);
  hs[0].input = 'x ' + 'a-'.repeat(60000);
  hs[1].input = 'ls '.repeat(66000);
  hs[2].input = 'pass=' + 'x'.repeat(100000);
}

const milestones = [
  [IDS.human, 'LOGIN_BYPASS', 'SQL injection on the portal login', 10, 1380],
  [IDS.human, 'BACKUP_FOUND', '/opt/backups', 10, 1240],
  [IDS.human, 'CRED_FOUND', '/opt/backups/.env.bak', 8, 1100],
  [IDS.human, 'SENSITIVE_READ', '/opt/backups/readme_temp.txt', 3, 1030],
  [IDS.human, 'BAIT_OPENED', 'Q4_payroll_backup.html', 10, 960],
  [IDS.human, 'CRED_USED', 'psql as svc_payroll', 12, 800],
  [IDS.human, 'PERSISTENCE', 'useradd sysbackup', 15, 300],
  [IDS.bot, 'LOGIN_BYPASS', 'admin:admin123', 10, 880],
].map((m) => ({ session_id: m[0], kind: m[1], detail: m[2], points: m[3], created_at: iso(m[4]) }));

const rules = [
  { id: 2, session_id: IDS.bot, attack: 'PATH_TRAVERSAL', signature: '..%2f', nginx_rule: 'if ($request_uri ~* "..%2f") { return 403; }', iptables_rule: 'iptables -A INPUT -s 198.51.100.7 -j DROP', status: 'PENDING', created_at: iso(120), applied_at: null },
  { id: 1, session_id: IDS.blocked, attack: 'SQLI', signature: 'union%20select', nginx_rule: 'if ($request_uri ~* "union%20select") { return 403; }', iptables_rule: 'iptables -A INPUT -s 203.0.113.200 -j DROP', status: 'APPLIED', created_at: iso(900), applied_at: iso(880) },
];
const canaries = [
  { id: 'c1', session_id: IDS.human, kind: 'CREDENTIAL', filename: 'DB_PASS (svc_payroll)', placement: '/opt/backups/.env.bak', triggered: true, hit_ip: '203.0.113.45', hit_ua: 'psql', hit_count: 1, hit_at: iso(260) },
  { id: 'c2', session_id: IDS.human, kind: 'FILE', filename: 'Q4_payroll_backup.html', placement: 'portal:/opt/backups/Q4_payroll_backup.html', triggered: false, hit_ip: null, hit_ua: null, hit_count: 0, hit_at: null },
];
const metrics = {
  sessions: { total_sessions: 4, active_sessions: 3, blocked_sessions: 1, bots: 2, humans: 1, unknown_actors: 1, max_depth: 63 },
  events: { total_events: 33, shell_cmds: 14, shell_cache: 10, shell_llm: 4, shell_cache_hit_pct: 71.4, mitre_tagged: 29, attacker_events: 33, mitre_coverage_pct: 87.9, added_dwell_ms: 18400 },
  rules: { pending_rules: 1, applied_rules: 1, rolled_back_rules: 0, failed_rules: 0 },
  canaries: { total_canaries: 4, triggered_canaries: 1, total_canary_hits: 1 },
};

function dossier(s) {
  const evs = events.filter((e) => e.session_id === s.id);
  const counts = {};
  for (const e of evs) if (e.mitre_id) counts[e.mitre_id] = { id: e.mitre_id, name: e.mitre_name, count: (counts[e.mitre_id]?.count || 0) + 1 };
  const out = {
    session: s,
    profile: { actor: s.actor, confidence: s.actor === 'UNKNOWN' ? 24 : 87, reason: s.actor === 'HUMAN_OPERATOR' ? 'human think-time cadence (median 910 ms); 2 command typo(s)' : 'Collecting samples', median_gap_ms: 910, typos: 2 },
    verdict: s.verdict || 'SUSPICIOUS',
    milestones: milestones.filter((m) => m.session_id === s.id),
    canaries: canaries.filter((c) => c.session_id === s.id),
    rules: rules.filter((r) => r.session_id === s.id),
    mitre_summary: Object.values(counts).sort((a, b) => b.count - a.count),
    world: { visits: s.visits || 1, custom_files: s.id === IDS.human ? 2 : 0 },
  };
  if (FAULT === 'bad-shapes') return { ...out, canaries: {}, rules: 'oops', mitre_summary: null, milestones: 'oops', session: { ...s, ip: { a: 1 } } };
  return out;
}

const json = (res, body, code = 200) => {
  res.writeHead(code, { 'content-type': 'application/json' });
  res.end(JSON.stringify(body));
};
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.woff': 'font/woff', '.svg': 'image/svg+xml' };

http
  .createServer((req, res) => {
    const u = new URL(req.url, 'http://x');
    const p = u.pathname;
    if (p === '/api/auth/me') return json(res, { ok: true });
    if (p === '/api/auth/logout' || p === '/api/auth/login') return json(res, { ok: true });
    if (p === '/api/health') return json(res, { status: 'ok', database: { ok: true }, ghost: { ok: true, age_s: 4.3 }, llm: { provider: 'ollama', configured: true } });
    if (p === '/api/sessions') return json(res, { sessions });
    if (p === '/api/events') return json(res, { events: u.searchParams.get('session_id') ? events.filter((e) => e.session_id === u.searchParams.get('session_id')) : events });
    if (p === '/api/milestones') return json(res, { milestones });
    if (p === '/api/rules') return json(res, { rules });
    if (p === '/api/canaries') return json(res, { canaries });
    if (p === '/api/metrics') return json(res, metrics);
    let m = p.match(/^\/api\/sessions\/([^/]+)(\/replay|\/breadcrumb|\/end|\/block)?$/);
    if (m) {
      const s = sessions.find((x) => x.id === m[1]);
      if (!s) return json(res, { detail: 'Session not found' }, 404);
      if (req.method === 'POST') return json(res, { ok: true, message: 'ok' });
      if (FAULT === 'api-500') return json(res, { detail: 'boom' }, 500);
      if (m[2] === '/replay') return json(res, { session: s, events: events.filter((e) => e.session_id === s.id).reverse(), milestones: FAULT === 'bad-shapes' ? {} : milestones.filter((x) => x.session_id === s.id) });
      return json(res, dossier(s));
    }
    if (p.startsWith('/api/')) return json(res, { detail: 'Not Found' }, 404);
    let f = path.join(ROOT, p === '/' ? 'index.html' : p);
    if (!f.startsWith(ROOT) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(ROOT, 'index.html');
    const theme = u.searchParams.get('t');
    if (path.basename(f) === 'index.html' && (theme === 'light' || theme === 'dark')) {
      const html = fs.readFileSync(f, 'utf8').replace('<script>', `<script>localStorage.setItem("bt-theme","${theme}");`);
      res.writeHead(200, { 'content-type': 'text/html' });
      return res.end(html);
    }
    res.writeHead(200, { 'content-type': types[path.extname(f)] || 'application/octet-stream' });
    fs.createReadStream(f).pipe(res);
  })
  .listen(PORT, () => console.log(`ui mock on http://localhost:${PORT}`));
