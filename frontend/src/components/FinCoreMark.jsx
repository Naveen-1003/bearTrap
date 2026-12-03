import React from 'react';

/** FinCore mark: three rising ledger bars in a pine tile with a lime top. Pure SVG, no external requests. */
export function FinCoreMark({ className = 'h-8 w-8', tone = 'pine' }) {
  const tile = tone === 'pine' ? '#0e4d3f' : '#c8e86b';
  const bar = tone === 'pine' ? '#e3efe9' : '#0e4d3f';
  const top = tone === 'pine' ? '#c8e86b' : '#072e25';
  return (
    <svg viewBox="0 0 32 32" className={className} role="img" aria-label="FinCore">
      <rect width="32" height="32" rx="7" fill={tile} />
      <rect x="7" y="17" width="4.5" height="8" rx="1" fill={bar} />
      <rect x="13.75" y="12" width="4.5" height="13" rx="1" fill={bar} />
      <rect x="20.5" y="7" width="4.5" height="18" rx="1" fill={bar} />
      <rect x="20.5" y="7" width="4.5" height="4" rx="1" fill={top} />
    </svg>
  );
}

export function FinCoreWordmark({ light = false, tone = 'pine' }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <FinCoreMark tone={tone} />
      <span className={`text-[17px] font-bold tracking-tight ${light ? 'text-white' : 'text-ink'}`}>
        FinCore
        <span className={`ml-1.5 font-medium ${light ? 'text-mist-2' : 'text-ink-3'}`}>Ops</span>
      </span>
    </span>
  );
}
