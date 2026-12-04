import React from 'react';
import { DepthGauge } from '@/components/DepthGauge.jsx';

const ACTOR = {
  AUTOMATED_BOT: { code: 'BOT', label: 'Bot', cell: 'bg-fill-bot' },
  HUMAN_OPERATOR: { code: 'HUM', label: 'Human', cell: 'bg-fill-human' },
};
const UNKNOWN = { code: 'UNK', label: 'Unclassified', cell: 'bg-[#aab6c6]' };

/**
 * One attacker as a flight strip. Cocked = new activity nobody has acknowledged: the strip slides out of line
 * and wears an amber outline. Selecting a strip acknowledges it and drops it back into line.
 */
export default function SessionStrip({ session, selected, cocked, onSelect, age }) {
  const actor = ACTOR[session.actor] || UNKNOWN;
  const where = session.surface === 'TERMINAL' ? 'Terminal' : 'Portal';
  return (
    <li className="pr-5">
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={selected}
        className={`group relative flex w-full items-stretch overflow-hidden rounded-[5px] border border-strip-edge bg-strip text-left text-strip-ink transition-transform duration-300 ease-out ${
          cocked ? 'translate-x-3 ring-2 ring-sig-amber' : ''
        } ${selected ? 'ring-2 ring-hi' : 'hover:bg-strip-hover'}`}
      >
        {/* callsign cell: who it is, in words as well as colour */}
        <span className={`flex w-14 shrink-0 items-center justify-center ${actor.cell} font-boardc font-bold leading-none text-strip-ink`}>
          <span className="text-[17px] tracking-wide">{actor.code}</span>
        </span>

        <span className="min-w-0 flex-1 px-3 py-2.5">
          <span className="block truncate font-boardc text-[22px] font-semibold leading-tight">{session.ip}</span>
          <span className="mt-0.5 block truncate text-[15px] text-strip-ink2">
            {where}, {session.event_count ?? 0} events, {age}
            {session.visits > 1 && <span className="font-semibold text-strip-ink">, visit {session.visits}</span>}
          </span>
          <span className="mt-1 flex flex-wrap gap-1.5">
            {cocked && (
              <span className="inline-block rounded-sm bg-fill-amber px-1.5 py-px text-[13px] font-bold leading-snug text-strip-ink">
                New activity
              </span>
            )}
            {session.blocked ? (
              <span className="inline-block rounded-sm bg-fill-bot px-1.5 py-px text-[12.5px] font-bold leading-snug text-strip-ink">
                Blocked
              </span>
            ) : session.end_reason ? (
              <span className="inline-block rounded-sm bg-strip-2 px-1.5 py-px text-[12.5px] font-semibold leading-snug text-strip-ink2">
                {session.end_reason}
              </span>
            ) : null}
          </span>
        </span>

        <span className="flex w-[6.25rem] shrink-0 flex-col justify-center gap-1.5 py-2.5 pr-3">
          <span className="self-end font-boardc text-[26px] font-bold leading-none">{session.depth ?? 0}</span>
          <DepthGauge depth={session.depth} onLight />
          <span className="sr-only">depth {session.depth ?? 0}</span>
        </span>
      </button>
    </li>
  );
}
