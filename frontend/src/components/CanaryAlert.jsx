import React from 'react';
import { AlertTriangle, Crosshair, X } from 'lucide-react';

/**
 * Unmistakable CRITICAL banner when a FILE, CREDENTIAL, or URL canary fires.
 */
export default function CanaryAlert({ alerts = [], onFocusSession, onDismiss }) {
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
      className="shrink-0 border-b border-sig-bot/60 bg-sig-bot/15 px-5 py-2 text-cloud"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
        <div className="flex min-w-0 flex-1 basis-[18rem] items-center gap-3">
          <AlertTriangle className="h-5 w-5 shrink-0 text-sig-bot" strokeWidth={2.5} aria-hidden="true" />
          <span className="shrink-0 rounded-sm bg-fill-bot px-1.5 py-0.5 font-boardc text-[13px] font-bold uppercase tracking-wide text-strip-ink">
            CRITICAL · {kind} CANARY
          </span>
          <p className="min-w-0 truncate text-[15px] text-cloud-2" title={`${placement} · ${hitIp}${ua ? ` · ${ua}` : ''}`}>
            <span className="font-semibold text-hi">{latest.message || `${canary.filename || 'Bait'} triggered`}</span>
            {' · '}Placement <span className="text-hi">{placement}</span> · From <span className="text-hi">{hitIp}</span> · Hits{' '}
            <span className="font-semibold text-hi">{hitCount}</span>
          </p>
          {alerts.length > 1 && (
            <span className="shrink-0 rounded bg-deck-900/70 px-2 py-0.5 text-[13px] font-medium text-cloud-2">+{alerts.length - 1} more</span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {sessionId && onFocusSession && (
            <button
              type="button"
              onClick={() => onFocusSession(sessionId)}
              className="inline-flex items-center gap-1.5 rounded bg-fill-amber px-3 py-1 text-[14px] font-bold text-strip-ink transition-colors hover:brightness-110"
            >
              <Crosshair className="h-4 w-4" aria-hidden="true" />
              Inspect session
            </button>
          )}
          {onDismiss && (
            <button
              type="button"
              onClick={() => onDismiss(latest.alertId)}
              aria-label="Dismiss canary alert"
              className="rounded border border-deck-500 p-1.5 text-cloud-2 transition-colors hover:border-cloud-3 hover:bg-deck-700 hover:text-hi"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
