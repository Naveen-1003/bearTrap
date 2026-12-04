import React from 'react';

/** BearTrap logo mark: two jaws and a trigger. Colours follow the active theme. */
export function TrapMark({ className = 'h-9 w-9' }) {
  const plate = { fill: 'rgb(var(--deck-700))', stroke: 'rgb(var(--deck-500))' };
  const jaw = { stroke: 'rgb(var(--cloud))' };
  return (
    <svg viewBox="0 0 40 40" className={className} role="img" aria-label="BearTrap">
      <rect x="1" y="1" width="38" height="38" rx="8" style={plate} />
      <path d="M7 17 L10.5 10 L14.5 17 L18.5 10 L22.5 17 L26.5 10 L30 17 L33 11" fill="none" style={jaw} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />
      <path d="M7 23 L10.5 30 L14.5 23 L18.5 30 L22.5 23 L26.5 30 L30 23 L33 29" fill="none" style={jaw} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx="20" cy="20" r="3.2" fill="#ffb938" />
    </svg>
  );
}

export default TrapMark;
