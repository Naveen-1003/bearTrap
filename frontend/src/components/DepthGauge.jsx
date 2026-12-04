import React from 'react';

/** Scale of the gauge: a bit above the bait chain's total so a full run nearly fills it. */
export const MAX_DEPTH = 80;
const CELLS = 10;

/** Ten cells fill as milestone points accrue. The number is always shown, so colour is never the only signal. */
export function DepthGauge({ depth = 0, onLight = false }) {
  const value = Math.max(0, Number(depth) || 0);
  const filled = Math.min(CELLS, Math.ceil((value / MAX_DEPTH) * CELLS));
  const on = onLight ? 'bg-strip-ink' : 'bg-fill-amber';
  const off = onLight ? 'bg-strip-2' : 'bg-deck-600';
  return (
    <div
      className="flex h-2 gap-[3px]"
      role="meter"
      aria-label="Depth"
      aria-valuemin={0}
      aria-valuemax={MAX_DEPTH}
      aria-valuenow={Math.min(value, MAX_DEPTH)}
      title={`Depth ${value}`}
    >
      {Array.from({ length: CELLS }, (_, i) => (
        <span key={i} className={`flex-1 rounded-[1px] transition-colors duration-300 ${i < filled ? on : off}`} />
      ))}
    </div>
  );
}
