import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Download, Printer, RotateCw } from 'lucide-react';
import '@/dashboard/casefile.css';
import {
  arr,
  sc,
  buildNarrative,
  buildRecommendations,
  canaryName,
  caseNumber,
  credentialNames,
  dwellMs,
  fmtUtc,
  hostsReached,
  kindLabel,
  actorLabel,
  redactDeep,
  redactEvent,
  redactText,
  sessionDurationMs,
  sortEvents,
  splitRedacted,
  summarizeDuration,
  truncate,
} from '@/lib/caseStory.js';

const FETCH_OPTS = { credentials: 'same-origin' };
const INPUT_MAX = 140;
const EDGE_ROWS = 200;
const REFETCH_DEBOUNCE_MS = 800;

/** Text with each redacted run drawn as a solid bar. All data is rendered as React text. */
function Red({ text }) {
  return (
    <>
      {splitRedacted(text).map((seg, i) =>
        seg.redacted ? (
          <span key={i} className="cf-redact" role="img" aria-label="redacted value">
            {seg.text}
          </span>
        ) : (
          <React.Fragment key={i}>{seg.text}</React.Fragment>
        ),
      )}
    </>
  );
}

function Section({ n, title, note, children }) {
  const id = `cf-h-${n}`;
  return (
    <section aria-labelledby={id} className="mt-9">
      <header className="cf-section-head flex flex-wrap items-baseline gap-x-3 border-b-2 border-paper-ink pb-1">
        <span className="font-board text-[13px] text-paper-ink2" aria-hidden="true">
          {String(n).padStart(2, '0')}
        </span>
        <h3 id={id} className="font-boardc text-lg font-bold uppercase tracking-wider">
          {title}
        </h3>
        {note && <span className="ml-auto text-[13px] text-paper-ink2">{note}</span>}
      </header>
      <div className="pt-3">{children}</div>
    </section>
  );
}

function Field({ label, children }) {
  return (
    <div className="cf-rule-dotted grid gap-x-4 py-1.5 sm:grid-cols-[9.5rem_1fr]">
      <dt className="text-[13.5px] uppercase tracking-wider text-paper-ink2">{label}</dt>
      <dd className="min-w-0 break-words text-[15px]">{children}</dd>
    </div>
  );
}

function Th({ children, className = '' }) {
  return (
    <th scope="col" className={`border-b border-paper-ink px-2 py-1.5 text-left text-[13px] font-bold uppercase tracking-wider text-paper-ink2 ${className}`}>
      {children}
    </th>
  );
}
const tdc = 'border-b border-paper-edge px-2 py-1.5 align-top text-[14px]';

function Chip({ children }) {
  return (
    <span className="inline-block whitespace-nowrap border border-paper-ink2 px-1.5 text-[12.5px] font-bold leading-5 text-paper-ink">
      {children}
    </span>
  );
}

const surfaceName = (s) => (s === 'TERMINAL' ? 'Terminal' : s === 'ADMIN_PORTAL' || s === 'PORTAL' ? 'Portal' : s || 'Unknown');
const clock = (iso) => {
  const d = iso ? new Date(iso) : null;
  return d && !Number.isNaN(d.getTime()) ? d.toISOString().slice(11, 19) : '';
};

function PageShell({ children }) {
  return (
    <div id="case-file-root" className="min-h-0 flex-1 overflow-y-auto bg-deck-700 px-3 py-5 sm:px-6">
      <div className="cf-wrap mx-auto w-full max-w-[56rem]">{children}</div>
    </div>
  );
}

export default function CaseFile({ session, onUnauthorized }) {
  const [data, setData] = useState(null); // { id, dossier, replay, at }
  const [err, setErr] = useState(null); // { id, message }
  const [tick, setTick] = useState(0);
  const unauthRef = useRef(onUnauthorized);
  unauthRef.current = onUnauthorized;

  const id = session?.id;
  const fetchedRef = useRef({ id: null, tick: -1 });
  useEffect(() => {
    if (!id) return undefined;
    let cancelled = false;
    let timer = null;
    const ctl = new AbortController();
    // First load for a session (or a Retry click) is immediate; live-update refetches are debounced.
    const immediate = fetchedRef.current.id !== id || fetchedRef.current.tick !== tick;
    const get = async (url) => {
      const res = await fetch(url, { ...FETCH_OPTS, signal: ctl.signal });
      if (res.status === 401) {
        const e = new Error('unauthorized');
        e.unauthorized = true;
        throw e;
      }
      if (!res.ok) throw new Error(res.status === 404 ? 'This session no longer exists (HTTP 404).' : `The server answered HTTP ${res.status}.`);
      return res.json();
    };
    const run = async () => {
      fetchedRef.current = { id, tick };
      try {
        const [dossier, replay] = await Promise.all([get(`/api/sessions/${id}`), get(`/api/sessions/${id}/replay`)]);
        if (cancelled) return;
        setErr(null);
        setData({ id, dossier, replay, at: new Date().toISOString() });
      } catch (e) {
        if (cancelled || e?.name === 'AbortError') return;
        if (e?.unauthorized) {
          unauthRef.current?.();
          return;
        }
        setErr({ id, message: e?.message || 'Could not load the case file.' });
      }
    };
    if (immediate) run();
    else timer = setTimeout(run, REFETCH_DEBOUNCE_MS);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      ctl.abort();
    };
  }, [id, session?.event_count, session?.depth, session?.blocked, session?.end_reason, tick]);

  const ready = data && data.id === id ? data : null;
  const failed = !ready && err && err.id === id ? err : null;

  const model = useMemo(() => {
    if (!ready) return null;
    const dossier = ready.dossier && typeof ready.dossier === 'object' ? ready.dossier : {};
    const replay = ready.replay && typeof ready.replay === 'object' ? ready.replay : {};
    const sess = { ...sc(session), ...sc(dossier.session) };
    const events = sortEvents(replay.events);
    const fromDossier = arr(dossier.milestones);
    const milestones = fromDossier.length ? fromDossier : arr(replay.milestones);
    const parts = {
      session: sess,
      profile: dossier.profile && typeof dossier.profile === 'object' ? sc(dossier.profile) : null,
      verdict: typeof dossier.verdict === 'string' && dossier.verdict ? dossier.verdict : typeof sess.verdict === 'string' ? sess.verdict : null,
      milestones: milestones.slice().sort((a, b) => new Date(a.created_at) - new Date(b.created_at)),
      events,
      canaries: arr(dossier.canaries),
      rules: arr(dossier.rules),
      mitre: arr(dossier.mitre_summary).filter((t) => t.id != null && t.id !== ''),
    };
    return {
      ...parts,
      world: dossier.world && typeof dossier.world === 'object' ? sc(dossier.world) : null,
      number: caseNumber(sess),
      narrative: buildNarrative(parts),
      recs: buildRecommendations(parts),
      creds: credentialNames(events, parts.canaries),
      hosts: hostsReached(events, sess.ip),
    };
  }, [ready, session]);

  const retry = useCallback(() => {
    setErr(null);
    setTick((n) => n + 1);
  }, []);

  const download = useCallback(() => {
    if (!model || !ready) return;
    const payload = {
      case_number: model.number,
      generated_at: ready.at,
      note: 'Evidence export from BearTrap Watch. Secret-looking values are replaced by a fixed-width run of block characters.',
      dossier: redactDeep(ready.dossier),
      events: model.events.map((e) => redactDeep(redactEvent(e))),
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `case-${model.number}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }, [model, ready]);

  if (!session) {
    return (
      <PageShell>
        <div className="cf-page mt-8 border border-paper-edge bg-paper px-6 py-16 text-center text-paper-ink">
          <p className="font-boardc text-xl font-bold">No case file open</p>
          <p className="mt-2 text-[15px] text-paper-ink2">Pick an attacker on the left to open its case file.</p>
        </div>
      </PageShell>
    );
  }

  if (!model) {
    return (
      <PageShell>
        <div className="cf-page mt-8 border border-paper-edge bg-paper px-6 py-16 text-center text-paper-ink">
          {failed ? (
            <div role="alert">
              <p className="font-boardc text-xl font-bold">Could not open this case file</p>
              <p className="mt-2 text-[15px] text-paper-ink2">{failed.message}</p>
              <button
                type="button"
                onClick={retry}
                className="mt-5 inline-flex items-center gap-2 border border-paper-ink bg-paper px-4 py-2 text-[15px] font-bold text-paper-ink hover:bg-paper-2"
              >
                <RotateCw className="h-4 w-4" aria-hidden="true" />
                Retry
              </button>
            </div>
          ) : (
            <p role="status" className="text-[15px] text-paper-ink2">
              Opening case file&hellip;
            </p>
          )}
        </div>
      </PageShell>
    );
  }

  const { session: s, profile, verdict, milestones, events, canaries, rules, mitre, world } = model;
  const v = verdict ? String(verdict).toUpperCase() : 'UNRATED';
  const malicious = v === 'MALICIOUS';
  const dur = sessionDurationMs(s);
  const dwell = dwellMs(events);
  const total = events.length;
  const capped = total > EDGE_ROWS * 2;
  const rows = capped ? [...events.slice(0, EDGE_ROWS), null, ...events.slice(-EDGE_ROWS)] : events;
  const points = milestones.reduce((n, m) => n + (Number(m.points) || 0), 0);
  const conf = Number(profile?.confidence);
  const state = s.blocked ? 'Blocked' : s.end_reason ? `Ended (${String(s.end_reason).toLowerCase().replace(/_/g, ' ')})` : 'Active, not ended';

  return (
    <PageShell>
      <div className="cf-noprint mb-3 flex flex-wrap justify-end gap-2">
        <button
          type="button"
          onClick={() => window.print()}
          className="inline-flex items-center gap-2 border border-deck-500 bg-deck-800 px-3 py-1.5 text-[14px] font-semibold text-hi hover:bg-deck-600"
        >
          <Printer className="h-4 w-4" aria-hidden="true" />
          Print / save as PDF
        </button>
        <button
          type="button"
          onClick={download}
          className="inline-flex items-center gap-2 border border-deck-500 bg-deck-800 px-3 py-1.5 text-[14px] font-semibold text-hi hover:bg-deck-600"
        >
          <Download className="h-4 w-4" aria-hidden="true" />
          Download evidence (JSON)
        </button>
      </div>

      <article className="cf-page border border-paper-edge bg-paper px-5 pb-8 pt-7 font-board text-paper-ink sm:px-10 sm:pt-9" aria-label={`Case file ${model.number}`}>
        {/* header */}
        <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-5 border-b-2 border-paper-ink pb-5">
          <div className="min-w-0">
            <p className="text-[13px] font-bold uppercase tracking-[0.28em] text-paper-ink2">Case file</p>
            <h2 className="mt-1 break-all font-boardc text-3xl font-bold leading-tight sm:text-4xl">{model.number}</h2>
            <p className="mt-1 text-[14px] text-paper-ink2">Attacker session evidence report</p>
          </div>
          <div className="pr-2 pt-2 text-center">
            <p
              className={`cf-stamp font-boardc text-2xl font-bold ${malicious ? 'text-stamp' : 'text-paper-ink'}`}
              aria-label={`Verdict: ${v}`}
            >
              {v}
            </p>
          </div>
        </header>

        {/* subject */}
        <Section n={1} title="Subject" note="from the session record">
          <dl>
            <Field label="IP address">{s.ip || 'not recorded'}</Field>
            <Field label="Surface">{surfaceName(s.surface)}</Field>
            <Field label="User agent">{s.user_agent ? <Red text={redactText(s.user_agent)} /> : 'not recorded'}</Field>
            <Field label="First seen">{fmtUtc(s.started_at) || 'not recorded'}</Field>
            <Field label="Last seen">{fmtUtc(s.ended_at || s.last_active_at) || 'not recorded'}</Field>
            <Field label="Duration">{dur != null ? summarizeDuration(dur) : 'unknown'}</Field>
            <Field label="Visits">
              {Number(world?.visits ?? s.visits) > 1 ? `Returning visitor, visit ${world?.visits ?? s.visits}` : 'First visit'}
              {Number(world?.custom_files) > 0 ? `; ${world.custom_files} file${world.custom_files === 1 ? '' : 's'} changed in its world` : ''}
            </Field>
            <Field label="Classification">
              {profile && profile.actor && profile.actor !== 'UNKNOWN' ? (
                <>
                  <span className="font-bold capitalize">{actorLabel(profile.actor)}</span>
                  {Number.isFinite(conf) ? `, ${conf}% confidence` : ''}
                </>
              ) : (
                <span className="font-bold">Unclassified</span>
              )}
              {profile?.reason && <span className="block text-[14px] text-paper-ink2">Reason: {profile.reason}</span>}
            </Field>
            <Field label="State">{state}</Field>
            <Field label="Events recorded">{total}</Field>
          </dl>
        </Section>

        {/* narrative */}
        <Section n={2} title="What happened" note="written from the recorded facts, no guesswork">
          <ol className="space-y-3">
            {model.narrative.map((p, i) => (
              <li key={i} className="grid grid-cols-[1.75rem_1fr] gap-x-2">
                <span className="text-[14px] font-bold text-paper-ink2" aria-hidden="true">
                  {i + 1}.
                </span>
                <p className="min-w-0 break-words text-[15.5px] leading-relaxed">
                  <Red text={p} />
                </p>
              </li>
            ))}
          </ol>
        </Section>

        {/* key moments */}
        <Section n={3} title="Key moments" note={milestones.length ? `${points} point${points === 1 ? '' : 's'} in total` : undefined}>
          {milestones.length === 0 ? (
            <p className="text-[15px] text-paper-ink2">No key moments were logged for this session.</p>
          ) : (
            <div className="cf-scroll overflow-x-auto">
              <table className="w-full min-w-[26rem] border-collapse">
                <caption className="sr-only">Key moments in time order</caption>
                <thead>
                  <tr>
                    <Th>Time</Th>
                    <Th>Moment</Th>
                    <Th>Detail</Th>
                    <Th className="text-right">Pts</Th>
                  </tr>
                </thead>
                <tbody>
                  {milestones.map((m, i) => (
                    <tr key={i}>
                      <td className={`${tdc} whitespace-nowrap`}>{clock(m.created_at)}</td>
                      <td className={`${tdc} font-bold`}>{String(m.kind || 'milestone').toLowerCase().replace(/_/g, ' ')}</td>
                      <td className={`${tdc} break-words`}>
                        <Red text={truncate(redactText(m.detail), 100)} />
                      </td>
                      <td className={`${tdc} text-right`}>{Number.isFinite(Number(m.points)) ? Number(m.points) : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>

        {/* timeline */}
        <Section n={4} title="Timeline" note={`${total} event${total === 1 ? '' : 's'}${dwell > 0 ? `, ${summarizeDuration(dwell)} dwell` : ''}; times in UTC`}>
          {total === 0 ? (
            <p className="text-[15px] text-paper-ink2">No events were recorded.</p>
          ) : (
            <>
              {capped && (
                <p className="mb-2 text-[14px] text-paper-ink2">
                  Showing the first {EDGE_ROWS} and last {EDGE_ROWS} of {total} events. The JSON download holds all of them.
                </p>
              )}
              <div className="cf-scroll overflow-x-auto">
                <table className="w-full min-w-[34rem] border-collapse" aria-label="Event timeline">
                  <thead>
                    <tr>
                      <Th>Time</Th>
                      <Th>Kind</Th>
                      <Th>Input</Th>
                      <Th>ATT&amp;CK</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((e, i) =>
                      e === null ? (
                        <tr key={`gap-${i}`}>
                          <td colSpan={4} className={`${tdc} text-center text-paper-ink2`}>
                            &hellip; {total - EDGE_ROWS * 2} events not shown &hellip;
                          </td>
                        </tr>
                      ) : (
                        <tr key={e.id ?? i}>
                          <td className={`${tdc} whitespace-nowrap`}>{clock(e.created_at)}</td>
                          <td className={`${tdc} whitespace-nowrap`}>{kindLabel(e.type)}</td>
                          <td className={`${tdc} break-all`}>
                            <Red text={truncate(redactText(redactEvent(e).input), INPUT_MAX)} />
                          </td>
                          <td className={`${tdc} whitespace-nowrap`}>{e.mitre_id ? <Chip>{e.mitre_id}</Chip> : null}</td>
                        </tr>
                      ),
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </Section>

        {/* ATT&CK */}
        <Section n={5} title="ATT&CK techniques" note="MITRE ATT&CK, as tagged by the engine">
          {mitre.length === 0 ? (
            <p className="text-[15px] text-paper-ink2">No techniques were tagged for this session.</p>
          ) : (
            <div className="cf-scroll overflow-x-auto">
              <table className="w-full min-w-[22rem] border-collapse">
                <caption className="sr-only">MITRE ATT&amp;CK techniques observed</caption>
                <thead>
                  <tr>
                    <Th>ID</Th>
                    <Th>Technique</Th>
                    <Th className="text-right">Events</Th>
                  </tr>
                </thead>
                <tbody>
                  {mitre.map((t) => (
                    <tr key={t.id}>
                      <td className={tdc}>
                        <Chip>{t.id}</Chip>
                      </td>
                      <td className={tdc}>{t.name || 'unnamed'}</td>
                      <td className={`${tdc} text-right`}>{t.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>

        {/* indicators */}
        <Section n={6} title="Indicators" note="values are never shown for secrets">
          <dl>
            <Field label="Source IP">{s.ip || 'not recorded'}</Field>
            <Field label="User agent">{s.user_agent ? <Red text={redactText(s.user_agent)} /> : 'not recorded'}</Field>
            <Field label="Canaries">
              {canaries.length === 0 ? (
                'None placed for this session'
              ) : (
                <ul className="space-y-1">
                  {canaries.map((c, i) => (
                    <li key={c.id ?? i}>
                      <span className="font-bold">{c.triggered ? 'Fired' : 'Not fired'}</span>
                      {': '}
                      {String(c.kind || 'canary').toLowerCase()} canary, {canaryName(c).replace(' at ', ', placed at ')}
                      {c.triggered && Number(c.hit_count) > 0 ? `, ${c.hit_count} hit${c.hit_count === 1 ? '' : 's'}${c.hit_ip ? ` from ${c.hit_ip}` : ''}` : ''}
                    </li>
                  ))}
                </ul>
              )}
            </Field>
            <Field label="Credentials named">{model.creds.length ? model.creds.join(', ') : 'None seen'}</Field>
            <Field label="Hosts named">{model.hosts.length ? model.hosts.join(', ') : 'None seen'}</Field>
          </dl>
        </Section>

        {/* response */}
        <Section n={7} title="Response taken">
          <p className="text-[15px]">
            {s.blocked ? 'The source address was blocked. ' : 'The source address has not been blocked. '}
            {s.end_reason ? `The session ended: ${String(s.end_reason).toLowerCase().replace(/_/g, ' ')}.` : 'The session has not been ended.'}
          </p>
          {rules.length === 0 ? (
            <p className="mt-2 text-[15px] text-paper-ink2">No defence rules were generated for this session.</p>
          ) : (
            <div className="cf-scroll mt-3 overflow-x-auto">
              <table className="w-full min-w-[30rem] border-collapse">
                <caption className="sr-only">Defence rules generated from this session</caption>
                <thead>
                  <tr>
                    <Th>Rule</Th>
                    <Th>Attack</Th>
                    <Th>Status</Th>
                    <Th>Created</Th>
                    <Th>Applied</Th>
                  </tr>
                </thead>
                <tbody>
                  {rules.map((r, i) => (
                    <tr key={r.id ?? i}>
                      <td className={tdc}>#{r.id}</td>
                      <td className={tdc}>{r.attack || 'unknown'}</td>
                      <td className={`${tdc} font-bold`}>{r.status || 'unknown'}</td>
                      <td className={`${tdc} whitespace-nowrap`}>{fmtUtc(r.created_at) || 'unknown'}</td>
                      <td className={`${tdc} whitespace-nowrap`}>{fmtUtc(r.applied_at) || 'not applied'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>

        {/* next steps */}
        <Section n={8} title="Recommended next steps" note="guidance only, not a finding">
          <ul className="space-y-2">
            {model.recs.map((r, i) => (
              <li key={i} className="grid grid-cols-[1.75rem_1fr] gap-x-2 text-[15px]">
                <span className="mt-1 inline-block h-4 w-4 border-2 border-paper-ink" aria-hidden="true" />
                <span className="min-w-0 break-words">{r}</span>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-[13.5px] text-paper-ink2">
            This checklist is template guidance derived from the data above. It does not replace an analyst&rsquo;s judgement.
          </p>
        </Section>

        <footer className="mt-10 border-t-2 border-paper-ink pt-3 text-[13.5px] text-paper-ink2">
          <p>Generated by BearTrap Watch from recorded events. Bot/human classification is a heuristic, not proof.</p>
          <p className="mt-1">
            Generated {fmtUtc(ready.at)} &middot; {model.number}
          </p>
        </footer>
      </article>
    </PageShell>
  );
}
