import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Crosshair, Volume2, VolumeX, X } from 'lucide-react';

const BTN =
  'inline-flex min-h-[2.75rem] min-w-[2.75rem] shrink-0 items-center justify-center rounded border border-deck-500 p-1.5 text-cloud-2 transition-colors hover:border-cloud-3 hover:bg-deck-700 hover:text-hi sm:min-h-0 sm:min-w-0';
const SOUND_KEY = 'beartrap.alertSound';
const EXPLAIN = {
  FILE: 'Someone opened a bait file that no real user has a reason to touch.',
  CREDENTIAL: 'A planted credential was used. Only an intruder who stole it could know it.',
  URL: 'A tracking link planted in a bait file was opened, so the file was read outside the trap.',
};

/** Short two-tone beep through WebAudio. Silent when the browser blocks audio before a click. */
function beep() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    [880, 660].forEach((hz, i) => {
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.frequency.value = hz;
      g.gain.value = 0.06;
      o.connect(g);
      g.connect(ctx.destination);
      o.start(ctx.currentTime + i * 0.18);
      o.stop(ctx.currentTime + i * 0.18 + 0.15);
    });
    setTimeout(() => ctx.close().catch(() => {}), 800);
  } catch {
    /* sound is optional */
  }
}

/**
 * Unmistakable CRITICAL banner when a FILE, CREDENTIAL, or URL canary fires.
 */
export default function CanaryAlert({ alerts = [], onFocusSession, onDismiss }) {
  const [sound, setSound] = useState(() => {
    try {
      return localStorage.getItem(SOUND_KEY) === '1';
    } catch {
      return false;
    }
  });
  const [open, setOpen] = useState(false);
  const seen = useRef(null);
  const topId = alerts[0]?.alertId ?? null;
  useEffect(() => {
    if (seen.current === null) {
      seen.current = topId; // alerts already open at load do not beep
      return;
    }
    if (topId && topId !== seen.current && sound) beep();
    seen.current = topId;
  }, [topId, sound]);

  const toggleSound = () => {
    const next = !sound;
    setSound(next);
    try {
      localStorage.setItem(SOUND_KEY, next ? '1' : '0');
    } catch {
      /* ignore */
    }
    if (next) beep();
  };

  if (!alerts.length) return null;
  const latest = alerts[0];
  const canary = latest.canary || {};
  const kind = canary.kind || 'CANARY';
  const placement = canary.placement || canary.filename || 'planted bait';
  const hitIp = latest.ip || canary.hit_ip || 'unknown';
  const hitCount = canary.hit_count || 1;
  const sessionId = latest.session_id || canary.session_id;

  const ua = latest.user_agent || canary.hit_ua;

  return (
    <section
      role="alert"
      aria-label="Critical canary alert"
      className="shrink-0 border-b border-sig-bot/60 bg-sig-bot/15 px-5 py-2 text-cloud motion-safe:animate-[pulse_1.2s_ease-in-out_2]"
    >
      <div className="flex items-center gap-3">
        <AlertTriangle className="h-5 w-5 shrink-0 text-sig-bot" strokeWidth={2.5} aria-hidden="true" />
        <span className="hidden shrink-0 rounded-sm bg-fill-bot px-1.5 py-0.5 font-boardc text-[13px] font-bold uppercase tracking-wide text-strip-ink sm:inline">
          Critical · {kind} canary
        </span>
        <p className="min-w-0 flex-1 truncate text-[15px] font-semibold text-hi" title={latest.message || `${canary.filename || 'Bait'} triggered`}>
          {latest.message || `${canary.filename || 'Bait'} triggered`}
        </p>
        {alerts.length > 1 && (
          <span className="shrink-0 rounded bg-deck-900/70 px-2 py-0.5 text-[13px] font-medium text-cloud-2">+{alerts.length - 1} more</span>
        )}
        {sessionId && onFocusSession && (
          <button
            type="button"
            onClick={() => onFocusSession(sessionId)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded bg-fill-amber px-3 py-1 text-[14px] font-bold text-strip-ink transition-colors hover:brightness-110"
          >
            <Crosshair className="h-4 w-4" aria-hidden="true" />
            <span className="hidden sm:inline">Inspect session</span>
            <span className="sm:hidden">Inspect</span>
          </button>
        )}
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className={`${BTN} gap-1 px-2.5 text-[13.5px] font-semibold`}
        >
          {open ? 'Less' : 'Details'}
        </button>
        <button
          type="button"
          onClick={toggleSound}
          aria-pressed={sound}
          aria-label={sound ? 'Turn alert sound off' : 'Turn alert sound on'}
          title={sound ? 'Alert sound on' : 'Alert sound off'}
          className={BTN}
        >
          {sound ? <Volume2 className="h-4 w-4" aria-hidden="true" /> : <VolumeX className="h-4 w-4" aria-hidden="true" />}
        </button>
        {onDismiss && (
          <button type="button" onClick={() => onDismiss(latest.alertId)} aria-label="Dismiss canary alert" className={BTN}>
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
      </div>
      {open && (
        <div className="mt-2 pl-8 text-[14.5px] leading-relaxed text-cloud-2">
          <p>
            {EXPLAIN[kind] || 'A planted canary fired, which only an intruder can cause.'} The attacker has not been told.
          </p>
          <p className="mt-0.5">
            Placement <span className="text-hi">{placement}</span> · From <span className="text-hi">{hitIp}</span> · Hits{' '}
            <span className="font-semibold text-hi">{hitCount}</span>
            {ua && <span className="block break-all text-cloud-3">{ua}</span>}
          </p>
        </div>
      )}
    </section>
  );
}
