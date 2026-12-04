// Pure derivation of the one-line "session story": what the attacker seems to want, how risky it is, what comes next.
// No React, no app imports, so Node can test it. It reads only what the dashboard already holds (session, milestones,
// that session's events) and never guesses beyond it: with little evidence the intent says so.

import { STATIONS, stationIndexOf } from './overviewStats.js';

const MAX_CMDS = 400;
const MAX_LEN = 300;

const has = (list, re) => list.some((c) => re.test(c));
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

const SIGNS = {
  recon: /^\s*(whoami|id|uname|hostname|pwd|ls|ps|w|who|uptime|netstat|ss|ifconfig|ip|df|free|env|history)\b/i,
  creds: /(\.env|\/etc\/(passwd|shadow)|id_rsa|\.ssh|sudo\s+-l|\.bash_history|password|secret|credential)/i,
  data: /(backup|payroll|ledger|\.zip|\.sql|\.csv|dump|scp|rsync|tar\s)/i,
  persist: /(useradd|adduser|crontab|authorized_keys|systemctl\s+enable|rc\.local)/i,
  payload: /((curl|wget)\s[^|]*\|\s*(ba)?sh|\/dev\/tcp\/|nc(at)?\s.*-e|mkfifo|chmod\s\+x)/i,
  lateral: /(\bpsql\b|\bmysql\b|\bssh\b|10\.24\.8\.14)/i,
  inject: /('|%27)\s*(or|and|union)\b|\bunion\b.*\bselect\b|<script|\.\.\/|\.\.%2f/i,
};

/** Next move, keyed by the furthest station reached (see STATIONS in overviewStats.js). */
const NEXT = {
  entry: 'try to sign in',
  login: 'open the web terminal',
  shell: 'look around /opt/backups',
  backup: 'open .env.bak or readme_temp.txt',
  cred: 'try the database credential',
  read: 'open the payroll bait file',
  bait: 'try the database credential',
  credused: 'reach the staging database host',
  host: 'plant a way back in or escalate to root',
  persist: 'escalate to root',
  root: 'stay quiet or wipe traces',
};

export const RISK_BANDS = [
  { max: 25, label: 'Low' },
  { max: 50, label: 'Medium' },
  { max: 75, label: 'High' },
  { max: 100, label: 'Critical' },
];

export function riskLabel(score) {
  return (RISK_BANDS.find((b) => score <= b.max) || RISK_BANDS[3]).label;
}

/**
 * @param {{session?: object, milestones?: object[], events?: object[], canaryHits?: number}} args
 * @returns {{intent: string, risk: number, riskLabel: string, next: string|null, line: string, evidence: string[]}}
 */
export function buildStory({ session, milestones, events, canaryHits = 0 } = {}) {
  const evs = (Array.isArray(events) ? events : []).filter(Boolean);
  const cmds = evs
    .filter((e) => e.type === 'SHELL_CMD')
    .slice(-MAX_CMDS)
    .map((e) => String(e.input ?? '').slice(0, MAX_LEN));
  const payloads = evs
    .filter((e) => e.type === 'LOGIN_ATTEMPT' || e.type === 'HTTP_PROBE')
    .slice(-MAX_CMDS)
    .map((e) => String(e.input ?? '').slice(0, MAX_LEN));

  const evidence = [];
  const sawPersist = has(cmds, SIGNS.persist);
  const sawPayload = has(cmds, SIGNS.payload);
  const sawLateral = has(cmds, SIGNS.lateral);
  const sawData = has(cmds, SIGNS.data);
  const sawCreds = has(cmds, SIGNS.creds);
  const sawRecon = has(cmds, SIGNS.recon);
  const sawInject = has(payloads, SIGNS.inject) || has(cmds, SIGNS.inject);

  let intent;
  if (sawPersist || sawLateral) {
    intent = 'Establishing a foothold';
    evidence.push(sawPersist ? 'planted a way back in' : 'moved toward the database');
  } else if (sawPayload) {
    intent = 'Delivering a payload';
    evidence.push('download-and-run command');
  } else if (sawCreds || sawData) {
    intent = 'Stealing credentials and data';
    evidence.push(sawCreds ? 'went after credential files' : 'went after backups');
  } else if (sawRecon) {
    intent = 'Reconnaissance';
    evidence.push('system and file enumeration');
  } else if (sawInject) {
    intent = 'Probing for a way in';
    evidence.push('injection or traversal payloads');
  } else if (cmds.length > 0 || payloads.length > 0) {
    intent = 'Exploring';
  } else {
    intent = 'Not enough activity to tell';
  }

  const depth = Math.max(0, Number(session?.depth) || 0);
  let risk = Math.min(60, Math.round(depth * 0.6));
  if (sawPayload) risk += 12;
  if (sawPersist) risk += 12;
  if (sawLateral) risk += 8;
  if (sawInject) risk += 6;
  if (canaryHits > 0) {
    risk += 20;
    evidence.push(plural(canaryHits, 'canary hit'));
  }
  if (session?.verdict === 'MALICIOUS') risk += 10;
  risk = Math.max(0, Math.min(100, risk));
  const label = riskLabel(risk);

  const idx = stationIndexOf(session, milestones);
  const next = idx >= 0 && STATIONS[idx] ? NEXT[STATIONS[idx].id] || null : null;
  const live = session && !session.blocked && !session.ended_at && !session.end_reason;
  const tail = live && next ? ` Likely next: ${next}.` : '';
  const line = `${intent}. Risk ${risk} of 100 (${label}).${tail}`;
  return { intent, risk, riskLabel: label, next: live ? next : null, line, evidence };
}
