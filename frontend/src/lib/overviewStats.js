// Pure derivations for the Overview tab (mission control). No React, no app imports, so Node can test it.
//
// The live attack map is the bait chain as one route. Each live attacker is a marker that sits on the furthest
// station it has reached and slides along the route when it gets deeper.

import { formatDwell, isMuted, actorCode } from './trapStats.js';

/** Route order. Each station maps to a milestone kind, except entry and shell which come from the session itself. */
export const STATIONS = [
  { id: 'entry', label: 'Portal entry', zone: 'Portal', kind: null },
  { id: 'login', label: 'Login bypass', zone: 'Portal', kind: 'LOGIN_BYPASS' },
  { id: 'shell', label: 'Shell access', zone: 'Server', kind: null },
  { id: 'backup', label: 'Backups found', zone: 'Server', kind: 'BACKUP_FOUND' },
  { id: 'cred', label: 'Credentials', zone: 'Server', kind: 'CRED_FOUND' },
  { id: 'read', label: 'Sensitive read', zone: 'Server', kind: 'SENSITIVE_READ' },
  { id: 'bait', label: 'Bait opened', zone: 'Server', kind: 'BAIT_OPENED' },
  { id: 'credused', label: 'Creds used', zone: 'Database', kind: 'CRED_USED' },
  { id: 'host', label: 'Host reached', zone: 'Database', kind: 'HOST_REACHED' },
  { id: 'persist', label: 'Persistence', zone: 'Server', kind: 'PERSISTENCE' },
  { id: 'root', label: 'Root access', zone: 'Server', kind: 'PRIV_ESC' },
];

const KIND_TO_INDEX = Object.fromEntries(STATIONS.filter((s) => s.kind).map((s) => [s.kind, STATIONS.indexOf(s)]));
const SHELL_INDEX = STATIONS.findIndex((s) => s.id === 'shell');
const BACKUP_INDEX = STATIONS.findIndex((s) => s.id === 'backup'); // first station of the bait chain
const CRITICAL_FROM = STATIONS.findIndex((s) => s.id === 'credused'); // using the stolen credential and everything after

const num = (v) => {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? n : 0;
};

/** Index of the furthest station a session has reached. */
export function stationIndexOf(session, sessionMilestones) {
  const ms = Array.isArray(sessionMilestones) ? sessionMilestones : [];
  let best = 0;
  for (const m of ms) {
    const i = m ? KIND_TO_INDEX[m.kind] : undefined;
    if (i != null && i > best) best = i;
  }
  if (session?.surface === 'TERMINAL' && best < SHELL_INDEX) best = SHELL_INDEX;
  return best;
}

/** Station indexes that at least one session has reached (drives the filled dots on the route). */
export function reachedStations(sessions, milestones) {
  const out = new Set([0]);
  const ms = milestones && typeof milestones === 'object' ? milestones : {};
  for (const s of Array.isArray(sessions) ? sessions : []) {
    if (!s) continue;
    for (const m of Array.isArray(ms[s.id]) ? ms[s.id] : []) {
      const i = m ? KIND_TO_INDEX[m.kind] : undefined;
      if (i != null) out.add(i);
    }
    if (s.surface === 'TERMINAL') out.add(SHELL_INDEX);
  }
  return out;
}

const MAX_MARKERS = 14;
const MAX_PER_STATION = 4;

/**
 * Markers for the map: live sessions first (newest activity first), then ended or blocked ones.
 * Each marker has its station index and its slot (how far up the stack it sits at that station).
 * Stations with more than MAX_PER_STATION markers report the rest in `overflow[stationIndex]`.
 */
export function buildMarkers(sessions, milestones) {
  const list = (Array.isArray(sessions) ? sessions : []).filter(Boolean);
  const ms = milestones && typeof milestones === 'object' ? milestones : {};
  const when = (s) => new Date(s.last_active_at || s.started_at || 0).getTime() || 0;
  const sorted = [...list].sort((a, b) => Number(isMuted(a)) - Number(isMuted(b)) || when(b) - when(a)).slice(0, MAX_MARKERS);
  const slots = {};
  const overflow = {};
  const markers = [];
  for (const s of sorted) {
    const station = stationIndexOf(s, ms[s.id]);
    const slot = slots[station] || 0;
    slots[station] = slot + 1;
    if (slot >= MAX_PER_STATION) {
      overflow[station] = (overflow[station] || 0) + 1;
      continue;
    }
    markers.push({
      id: s.id,
      ip: s.ip,
      code: actorCode(s.actor),
      muted: isMuted(s),
      depth: num(s.depth),
      events: num(s.event_count),
      station,
      slot,
      lastActive: when(s),
    });
  }
  return { markers, overflow };
}

export const THREAT = {
  calm: { level: 'calm', label: 'Calm', order: 0 },
  watching: { level: 'watching', label: 'Watching', order: 1 },
  elevated: { level: 'elevated', label: 'Elevated', order: 2 },
  critical: { level: 'critical', label: 'Critical', order: 3 },
};

const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

/**
 * Threat level from live sessions only (ended or blocked sessions no longer count):
 *  critical = a live attacker used the stolen credential or went deeper, or a canary alert is open
 *  elevated = a live attacker is inside the bait chain
 *  watching = a live attacker is in the trap
 *  calm     = nobody live
 */
export function threatLevel(sessions, milestones, openCanaryAlerts = 0) {
  const live = (Array.isArray(sessions) ? sessions : []).filter((s) => s && !isMuted(s));
  const ms = milestones && typeof milestones === 'object' ? milestones : {};
  let deepest = -1;
  for (const s of live) deepest = Math.max(deepest, stationIndexOf(s, ms[s.id]));
  const inBait = live.filter((s) => stationIndexOf(s, ms[s.id]) >= BACKUP_INDEX).length;
  const critical = live.filter((s) => stationIndexOf(s, ms[s.id]) >= CRITICAL_FROM).length;
  const alerts = num(openCanaryAlerts);

  if (critical > 0 || alerts > 0) {
    const parts = [];
    if (critical > 0) parts.push(`${plural(critical, 'attacker')} used the stolen credential or went deeper`);
    if (alerts > 0) parts.push(`${plural(alerts, 'canary alert')} open`);
    return { ...THREAT.critical, reason: `${parts.join('; ')}.` };
  }
  if (inBait > 0) return { ...THREAT.elevated, reason: `${plural(inBait, 'attacker')} inside the bait chain.` };
  if (live.length > 0) return { ...THREAT.watching, reason: `${plural(live.length, 'attacker')} in the trap, still near the entrance.` };
  return { ...THREAT.calm, reason: 'No live attackers right now.' };
}

/** The four headline tiles. Live counts come from the sessions list, totals from /api/metrics (may be null). */
export function kpis(sessions, metrics) {
  const live = (Array.isArray(sessions) ? sessions : []).filter((s) => s && !isMuted(s));
  const bots = live.filter((s) => s.actor === 'AUTOMATED_BOT').length;
  const humans = live.filter((s) => s.actor === 'HUMAN_OPERATOR').length;
  const unknown = live.length - bots - humans;
  const e = metrics?.events || {};
  const r = metrics?.rules || {};
  const sm = metrics?.sessions || {};
  const dwellMs = num(e.added_dwell_ms);
  const applied = num(r.applied_rules);
  const blockedSessions = num(sm.blocked_sessions);
  return {
    active: live.length,
    activeSub: live.length ? `${plural(bots, 'bot')}, ${plural(humans, 'human')}, ${unknown} unclassified` : 'Waiting for the next visitor',
    dwellMs,
    dwellText: formatDwell(dwellMs),
    commands: num(e.shell_cmds),
    cachePct: Math.round(num(e.shell_cache_hit_pct)),
    blocks: applied + blockedSessions,
    applied,
    blockedSessions,
    pending: num(r.pending_rules),
  };
}
