import React from 'react';
import { Check } from 'lucide-react';

/** The bait chain, in the order an attacker meets it, with the points each stage is worth. */
export const STAGES = [
  { kind: 'BACKUP_FOUND', label: 'Found backups', points: 10 },
  { kind: 'CRED_FOUND', label: 'Found credentials', points: 8 },
  { kind: 'SENSITIVE_READ', label: 'Read sensitive file', points: 3 },
  { kind: 'BAIT_OPENED', label: 'Opened bait', points: 10 },
  { kind: 'CRED_USED', label: 'Used credentials', points: 12 },
  { kind: 'HOST_REACHED', label: 'Reached another host', points: 12 },
  { kind: 'PERSISTENCE', label: 'Planted persistence', points: 15 },
  { kind: 'PRIV_ESC', label: 'Became root', points: 12 },
];

/**
 * How far down the chain one attacker has got. Reached stages are filled amber and carry the points actually scored;
 * stages not reached yet stay outlined, so the gap to the bottom is visible at a glance.
 */
export default function DescentTrack({ milestones = [], compact = false }) {
  const reached = new Map();
  for (const m of milestones) {
    reached.set(m.kind, (reached.get(m.kind) || 0) + (Number(m.points) || 0));
  }
  const done = STAGES.filter((s) => reached.has(s.kind)).length;

  if (compact) {
    // One row of pips: full labels live in the Investigation graph and in each pip's tooltip.
    return (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <p className="text-[15px] text-cloud-2">
          <span className="font-semibold text-hi">{done} of {STAGES.length}</span> bait-chain stages
        </p>
        <ol className="flex items-center" aria-label="Bait chain progress">
          {STAGES.map((s, i) => {
            const hit = reached.has(s.kind);
            return (
              <li key={s.kind} className="flex items-center" title={`${s.label}: ${hit ? `scored ${reached.get(s.kind)}` : `${s.points} pts available`}`}>
                {i > 0 && <span className={`h-0.5 w-2.5 ${hit && reached.has(STAGES[i - 1].kind) ? 'bg-fill-amber' : 'bg-deck-600'}`} aria-hidden="true" />}
                <span
                  className={`flex h-6 w-6 items-center justify-center rounded-full border-2 ${
                    hit ? 'border-sig-amber bg-fill-amber text-strip-ink' : 'border-deck-500 bg-deck-800 text-cloud-3'
                  }`}
                >
                  {hit ? <Check className="h-3 w-3" strokeWidth={3} aria-hidden="true" /> : <span className="text-[13px] font-semibold leading-none">{i + 1}</span>}
                </span>
                <span className="sr-only">{s.label}{hit ? ' scored' : ' not reached'}</span>
              </li>
            );
          })}
        </ol>
      </div>
    );
  }

  return (
    <div>
      <p className="mb-3 text-[15px] text-cloud-2">
        <span className="font-semibold text-hi">{done} of {STAGES.length}</span> bait-chain stages reached
      </p>
      <ol className="grid grid-cols-2 gap-x-3 gap-y-4 sm:grid-cols-4 xl:grid-cols-8">
        {STAGES.map((s, i) => {
          const hit = reached.has(s.kind);
          return (
            <li key={s.kind} className="relative min-w-0">
              {/* connector to the next stage, drawn once per row on wide screens */}
              {i < STAGES.length - 1 && (
                <span
                  className={`absolute left-8 top-[15px] hidden h-0.5 w-[calc(100%-1.5rem)] xl:block ${
                    hit && reached.has(STAGES[i + 1].kind) ? 'bg-fill-amber' : 'bg-deck-600'
                  }`}
                  aria-hidden="true"
                />
              )}
              <div className="relative flex items-center gap-2.5">
                <span
                  className={`relative z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 ${
                    hit ? 'border-sig-amber bg-fill-amber text-strip-ink' : 'border-deck-500 bg-deck-800 text-cloud-3'
                  }`}
                >
                  {hit ? <Check className="h-4 w-4" strokeWidth={3} aria-hidden="true" /> : <span className="text-xs font-semibold">{i + 1}</span>}
                </span>
              </div>
              <p className={`mt-1.5 text-[15px] font-semibold leading-tight ${hit ? 'text-hi' : 'text-cloud-3'}`}>{s.label}</p>
              <p className={`text-sm ${hit ? 'font-semibold text-sig-amber' : 'text-cloud-3'}`}>
                {hit ? `+${reached.get(s.kind)}` : `${s.points} pts`}
                <span className="sr-only">{hit ? ' scored' : ' available'}</span>
              </p>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
