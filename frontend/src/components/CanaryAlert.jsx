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

  return (
    <section
      role="alert"
      aria-label="Critical canary alert"
      className="shrink-0 border-b border-sig-bot/60 bg-sig-bot/15 px-5 py-3 text-cloud"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded bg-sig-bot text-strip-ink">
            <AlertTriangle className="h-5 w-5" strokeWidth={2.5} aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-sm bg-sig-bot px-1.5 py-0.5 font-boardc text-[13px] font-bold uppercase tracking-wide text-strip-ink">
                CRITICAL · {kind} CANARY
              </span>
              <span className="text-[16px] font-semibold text-white">
                {latest.message || `${canary.filename || 'Bait'} triggered`}
              </span>
              {alerts.length > 1 && (
                <span className="rounded bg-deck-900/70 px-2 py-0.5 text-[13px] font-medium text-cloud-2">
                  +{alerts.length - 1} more
                </span>
              )}
            </div>
            <p className="mt-0.5 truncate text-[14px] text-cloud-2">
              Placement <span className="font-mono text-white">{placement}</span> · Hit from{' '}
              <span className="font-mono text-white">{hitIp}</span> · Hits{' '}
              <span className="font-semibold text-white">{hitCount}</span>
              {(latest.user_agent || canary.hit_ua) && (
                <span className="ml-2 text-cloud-3">UA: {(latest.user_agent || canary.hit_ua).slice(0, 72)}</span>
              )}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {sessionId && onFocusSession && (
            <button
              type="button"
              onClick={() => onFocusSession(sessionId)}
              className="inline-flex items-center gap-1.5 rounded bg-sig-amber px-3 py-1.5 text-[14px] font-bold text-strip-ink transition-colors hover:bg-[#ffc762]"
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
              className="rounded border border-deck-500 p-1.5 text-cloud-2 transition-colors hover:border-cloud-3 hover:bg-deck-700 hover:text-white"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>
    </section>
  );
}

