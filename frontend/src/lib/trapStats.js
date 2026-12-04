// Pure derivations for the trap layout strip. No React, no app imports.

export const STAGES = ['entry', 'shell', 'bait', 'tripwire'];
export const MAX_MARKERS = 6;

const BAIT_KINDS = new Set([
  'BACKUP_FOUND', 'CRED_FOUND', 'SENSITIVE_READ', 'BAIT_OPENED',
  'CRED_USED', 'HOST_REACHED', 'PERSISTENCE', 'PRIV_ESC',
]);

const num = (v) => {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? n : 0;
};

/** 18 s, 4 min 12 s, 2 h 5 min. Bad input is 0 s. */
export function formatDwell(ms) {
  const sec = Math.round(num(ms) / 1000);
  if (sec < 60) return `${sec} s`;
  if (sec < 3600) {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return s ? `${m} min ${s} s` : `${m} min`;
  }
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return m ? `${h} h ${m} min` : `${h} h`;
}

/** Furthest stage a session reached: 'entry' | 'shell' | 'bait'. */
export function stageOf(session, sessionMilestones) {
  const ms = Array.isArray(sessionMilestones) ? sessionMilestones : [];
  if (ms.some((m) => m && BAIT_KINDS.has(m.kind))) return 'bait';
  if (ms.length > 0 || session?.surface === 'TERMINAL') return 'shell';
  return 'entry';
}

export function actorCode(actor) {
  if (actor === 'AUTOMATED_BOT') return 'BOT';
  if (actor === 'HUMAN_OPERATOR') return 'HUM';
  return 'UNK';
}

export function isMuted(session) {
  return Boolean(session?.blocked || session?.ended_at || session?.end_reason);
}

/**
 * { entry, shell, bait, tripwire } each { total, shown: [{id, code, muted}], overflow, bots, humans, unknown }.
 * Live sessions are listed before muted ones. The tripwire stage is never filled per session.
 */
export function groupByStage(sessions, milestones) {
  const out = {};
  for (const k of STAGES) out[k] = { total: 0, shown: [], overflow: 0, bots: 0, humans: 0, unknown: 0 };
  const list = Array.isArray(sessions) ? sessions : [];
  const ms = milestones && typeof milestones === 'object' ? milestones : {};
  const all = { entry: [], shell: [], bait: [] };
  for (const s of list) {
    if (!s) continue;
    const stage = stageOf(s, ms[s.id]);
    const code = actorCode(s.actor);
    all[stage].push({ id: s.id, code, muted: isMuted(s) });
    const g = out[stage];
    g.total += 1;
    if (code === 'BOT') g.bots += 1;
    else if (code === 'HUM') g.humans += 1;
    else g.unknown += 1;
  }
  for (const k of Object.keys(all)) {
    const sorted = [...all[k].filter((x) => !x.muted), ...all[k].filter((x) => x.muted)];
    out[k].shown = sorted.slice(0, MAX_MARKERS);
    out[k].overflow = Math.max(0, sorted.length - MAX_MARKERS);
  }
  return out;
}

/** Headline and supporting numbers from the /api/metrics object (may be null or partial). */
export function headline(metrics) {
  const e = metrics?.events || {};
  const r = metrics?.rules || {};
  const c = metrics?.canaries || {};
  const dwellMs = num(e.added_dwell_ms);
  return {
    dwellMs,
    dwellText: formatDwell(dwellMs),
    techniquePct: Math.round(num(e.mitre_coverage_pct)),
    techniqueTagged: num(e.mitre_tagged),
    canaryHits: num(c.total_canary_hits),
    canariesTripped: num(c.triggered_canaries),
    canaries: num(c.total_canaries),
    rulesApplied: num(r.applied_rules),
    rulesPending: num(r.pending_rules),
    cache: num(e.shell_cache),
    llm: num(e.shell_llm),
    cachePct: Math.round(num(e.shell_cache_hit_pct)),
  };
}

/** One-line plain summary for screen readers. */
export function summarize(sessions, metrics, milestones) {
  const g = groupByStage(sessions, milestones);
  const h = headline(metrics);
  const n = (x, w) => `${x} ${w}${x === 1 ? '' : 's'}`;
  return (
    `Attacker time wasted: ${h.dwellText}. Trap schematic, furthest stage of known sessions: ` +
    `${n(g.entry.total, 'session')} at the entry portal, ${n(g.shell.total, 'session')} in the virtual shell, ` +
    `${n(g.bait.total, 'session')} in the bait chain. ` +
    `${n(h.canaryHits, 'canary hit')}, ${n(h.rulesApplied, 'rule')} enforced, ${h.rulesPending} waiting for approval.`
  );
}
