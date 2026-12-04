// Pure logic for the Investigation view's attack-path graph. No React, no app imports (so Node can test it).
//
// The graph is the BearTrap bait chain (docs/FINAL_PLAN.md, M2) in three zones:
//   Portal :8080 -> prod-fin-srv-01 (shell) -> db-admin 10.24.8.14
// A node is REACHED only on real evidence: its milestone, a CRED_USE / PERSISTENCE / CANARY_HIT event, or a canary that
// fired on it. Command patterns (ls backups, psql ...) only supply "evidence events" to show; they never mark a node reached.

export const ZONES = [
  { id: 'portal', label: 'Portal :8080' },
  { id: 'server', label: 'prod-fin-srv-01' },
  { id: 'db', label: 'db-admin 10.24.8.14' },
];

// Every pattern runs on text capped at MAX_TEXT chars and uses bounded gaps, so a hostile 200 KB command cannot stall the tab.
const MAX_TEXT = 500;
const SQLI_RE = /('|%27)\s{0,20}(or|and|union)\b|\bunion\b[\s\S]{0,200}\bselect\b|--\s{0,20}$|;\s{0,20}--|\bor\b\s{1,20}1\s{0,20}=\s{0,20}1/i;
const SESSION_OK_RE = /session issued|^\s{0,20}2\d\d\b|\bok\b/i;

/** order = how deep the step is (used for "furthest point reached"); label is short enough for a graph node. */
export const NODES = [
  {
    id: 'login', label: 'Login bypass', zone: 'portal', kind: 'LOGIN_BYPASS', order: 1,
    title: 'Got into the portal without valid credentials',
    match: (ev, text) => ev.type === 'LOGIN_ATTEMPT' && (SQLI_RE.test(text) || SESSION_OK_RE.test(String(ev.response ?? '').slice(0, MAX_TEXT))),
  },
  {
    id: 'backup', label: 'Backups found', zone: 'server', kind: 'BACKUP_FOUND', order: 2,
    title: 'Found the /opt/backups folder',
    match: (ev, text) => /\b(ls|cd|find|tree|dir|stat)\b[^\n]{0,200}backups/i.test(text),
  },
  {
    id: 'cred', label: 'Credentials', zone: 'server', kind: 'CRED_FOUND', order: 3,
    title: 'Found the fake database credential in .env.bak',
    match: (ev, text) => /\.env\.bak/i.test(text),
  },
  {
    id: 'read', label: 'Sensitive read', zone: 'server', kind: 'SENSITIVE_READ', order: 4,
    title: 'Read readme_temp.txt, which hints at the archive password',
    match: (ev, text) => /readme_temp/i.test(text),
  },
  {
    id: 'bait', label: 'Bait opened', zone: 'server', kind: 'BAIT_OPENED', order: 5,
    title: 'Opened the Q4 payroll bait file (tracking pixel)',
    match: (ev, text) => /Q4_payroll_backup/i.test(text),
  },
  {
    id: 'credused', label: 'Creds used', zone: 'db', kind: 'CRED_USED', order: 6,
    title: 'Used the stolen credential against the fake database',
    match: (ev, text) => ev.type === 'CRED_USE' || /\b(psql|mysql|mariadb|sqlcmd)\b/i.test(text),
  },
  {
    id: 'host', label: 'Host reached', zone: 'db', kind: 'HOST_REACHED', order: 7,
    title: 'Reached the staging database host 10.24.8.14',
    match: (ev, text) => /10\.24\.8\.14/.test(text),
  },
  {
    id: 'persist', label: 'Persistence', zone: 'server', kind: 'PERSISTENCE', order: 8,
    title: 'Planted a way back in (new account or key)',
    match: (ev, text) => ev.type === 'PERSISTENCE' || /\b(useradd|adduser)\b|authorized_keys|crontab\s{1,20}-|systemctl\s+enable/i.test(text),
  },
  {
    id: 'root', label: 'Root access', zone: 'server', kind: 'PRIV_ESC', order: 9,
    title: 'Became root with sudo',
    match: (ev, text) => /\bsudo\s+(-i|-s|su\b|bash\b|sh\b)|\bsu\s+(-\s*|root)(\s|$)/i.test(text),
  },
];

/** The order things can happen in. An edge is "active" only when both ends are reached. */
export const EDGES = [
  { id: 'login>backup', from: 'login', to: 'backup' },
  { id: 'backup>cred', from: 'backup', to: 'cred' },
  { id: 'cred>read', from: 'cred', to: 'read' },
  { id: 'read>bait', from: 'read', to: 'bait' },
  { id: 'cred>credused', from: 'cred', to: 'credused' },
  { id: 'credused>host', from: 'credused', to: 'host' },
  { id: 'cred>persist', from: 'cred', to: 'persist' },
  { id: 'cred>root', from: 'cred', to: 'root' },
];

const KIND_TO_NODE = Object.fromEntries(NODES.map((n) => [n.kind, n.id]));
const WEB_RULE_RE = /sql|xss|path|travers|brute|login|stuff|lfi|rfi|inject|scan|web|http|admin/i;
const RULE_PRIORITY = ['PENDING', 'APPLIED', 'FAILED', 'ROLLED_BACK'];

const asArray = (v) => (Array.isArray(v) ? v.filter((x) => x && typeof x === 'object') : []);
const str = (v) => (v == null ? '' : String(v));
const cap = (v) => str(v).slice(0, MAX_TEXT);
const time = (iso) => {
  const t = iso ? new Date(iso).getTime() : NaN;
  return Number.isFinite(t) ? t : null;
};
const byTimeThenId = (a, b) => {
  const ta = time(a.created_at);
  const tb = time(b.created_at);
  if (ta != null && tb != null && ta !== tb) return ta - tb;
  if (ta != null && tb == null) return -1;
  if (ta == null && tb != null) return 1;
  const ia = Number(a.id);
  const ib = Number(b.id);
  return Number.isFinite(ia) && Number.isFinite(ib) ? ia - ib : 0;
};

/** Which node a canary or a CANARY_HIT line belongs to, from where it is planted / what it is called. */
export function canaryNodeId(canary) {
  const text = `${cap(canary.placement)} ${cap(canary.filename)} ${cap(canary.input)}`;
  if (/Q4_payroll|bait/i.test(text)) return 'bait';
  if (/readme/i.test(text)) return 'read';
  if (/\.env\.bak|DB_PASS|credential/i.test(text)) return 'cred';
  if (/sysbackup|authorized_keys|useradd/i.test(text)) return 'persist';
  if (/\/opt\/backups\/?(\s|$)/i.test(text)) return 'backup';
  const kind = cap(canary.kind).toUpperCase();
  if (kind === 'CREDENTIAL') return 'cred';
  if (kind === 'FILE' || kind === 'URL' || kind === 'DOCUMENT') return 'bait';
  return null;
}

export function buildAttackPath({ milestones, events, canaries, rules } = {}) {
  const ms = asArray(milestones);
  const evs = [];
  const seenIds = new Set();
  for (const ev of asArray(events).slice().sort(byTimeThenId)) {
    if (ev.id != null) {
      if (seenIds.has(ev.id)) continue;
      seenIds.add(ev.id);
    }
    evs.push(ev);
  }
  const cans = asArray(canaries);
  const rls = asArray(rules);

  // one record per node
  const nodes = NODES.map((def) => ({
    id: def.id, label: def.label, title: def.title, zone: def.zone, kind: def.kind, order: def.order,
    reached: false, reachedBy: null, points: null, at: null, detail: '', occurrences: 0,
    evidenceEvents: [], canaries: [], tripwire: null, rule: null,
  }));
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));

  // 1. milestones (unknown kinds are counted and ignored; duplicates collapse to the earliest)
  let unknownMilestones = 0;
  for (const m of ms.slice().sort(byTimeThenId)) {
    const node = byId[KIND_TO_NODE[cap(m.kind).toUpperCase()]];
    if (!node) { unknownMilestones += 1; continue; }
    node.occurrences += 1;
    if (node.reachedBy === 'milestone') continue;
    const pts = Number(m.points);
    node.reached = true;
    node.reachedBy = 'milestone';
    node.points = m.points != null && Number.isFinite(pts) ? pts : null;
    node.at = m.created_at ?? null;
    node.detail = cap(m.detail);
  }

  // 2. events: evidence for display, plus the three event types that count as proof on their own
  for (const ev of evs) {
    const text = cap(ev.input);
    for (const def of NODES) {
      let hit = false;
      try { hit = Boolean(def.match(ev, text)); } catch { hit = false; }
      if (hit) byId[def.id].evidenceEvents.push(ev);
    }
    let proofId = null;
    if (ev.type === 'CRED_USE') proofId = 'credused';
    else if (ev.type === 'PERSISTENCE') proofId = 'persist';
    else if (ev.type === 'CANARY_HIT') proofId = canaryNodeId({ input: text });
    if (proofId && byId[proofId]) {
      const node = byId[proofId];
      if (ev.type === 'CANARY_HIT' && !node.evidenceEvents.includes(ev)) node.evidenceEvents.push(ev);
      markReachedByEvidence(node, ev.type === 'CANARY_HIT' ? 'canary' : 'event', ev.created_at, text);
      if (ev.type === 'CANARY_HIT') {
        node.tripwire = node.tripwire || { fired: true, count: 0, at: null, items: [] };
        node.tripwire.count += 1;
        node.tripwire.at = node.tripwire.at ?? ev.created_at ?? null;
      }
    }
  }

  // 3. canaries
  for (const c of cans) {
    const id = canaryNodeId(c);
    const node = id ? byId[id] : null;
    if (!node) continue;
    const fired = Boolean(c.triggered);
    node.canaries.push({
      id: c.id ?? null, kind: cap(c.kind), filename: cap(c.filename), placement: cap(c.placement), triggered: fired,
      hit_count: Number.isFinite(Number(c.hit_count)) ? Number(c.hit_count) : 0, hit_at: c.hit_at ?? null,
    });
    if (fired) {
      // a real canary record replaces the count inferred from a CANARY_HIT log line (same hit, counted once)
      if (node.tripwire && node.tripwire.items.length === 0) node.tripwire = { fired: true, count: 0, at: null, items: [] };
      node.tripwire = node.tripwire || { fired: true, count: 0, at: null, items: [] };
      node.tripwire.count += Math.max(1, Number(c.hit_count) || 0);
      node.tripwire.at = node.tripwire.at ?? c.hit_at ?? null;
      node.tripwire.items.push(node.canaries[node.canaries.length - 1]);
      markReachedByEvidence(node, 'canary', c.hit_at, `${cap(c.filename)} ${cap(c.placement)}`.trim());
    }
  }

  // furthest = the deepest reached step
  let furthestNode = null;
  for (const n of nodes) if (n.reached && (!furthestNode || n.order > furthestNode.order)) furthestNode = n;

  // 4. rules: web-attack rules sit on the front door, the rest on the furthest point the attacker got to
  const ruleBuckets = {};
  for (const r of rls) {
    const target = WEB_RULE_RE.test(cap(r.attack)) || !furthestNode ? 'login' : furthestNode.id;
    (ruleBuckets[target] = ruleBuckets[target] || []).push({ id: r.id ?? null, attack: cap(r.attack), status: cap(r.status).toUpperCase() });
  }
  for (const [nodeId, list] of Object.entries(ruleBuckets)) {
    const rank = (s) => { const i = RULE_PRIORITY.indexOf(s); return i === -1 ? RULE_PRIORITY.length : i; };
    const top = list.slice().sort((a, b) => rank(a.status) - rank(b.status))[0];
    byId[nodeId].rule = { status: top.status || 'UNKNOWN', count: list.length, items: list };
  }

  const edges = EDGES.map((e) => ({ ...e, active: Boolean(byId[e.from]?.reached && byId[e.to]?.reached) }));
  const reachedNodes = nodes.filter((n) => n.reached);
  const totals = {
    nodes: nodes.length,
    reached: reachedNodes.length,
    points: reachedNodes.reduce((s, n) => s + (n.points || 0), 0),
    tripwiresFired: nodes.filter((n) => n.tripwire).length,
    rulesPending: rls.filter((r) => cap(r.status).toUpperCase() === 'PENDING').length,
    rulesApplied: rls.filter((r) => cap(r.status).toUpperCase() === 'APPLIED').length,
    unknownMilestones,
  };
  return { nodes, edges, furthestNode, totals };
}

function markReachedByEvidence(node, how, at, detail) {
  if (node.reached) {
    if (node.at == null && at) node.at = at;
    return;
  }
  node.reached = true;
  node.reachedBy = how;
  node.at = at ?? null;
  node.detail = detail || '';
}
