import React, { useState } from 'react';
import { AlertCircle, KeyRound, Loader2 } from 'lucide-react';
import { FinCoreWordmark } from '@/components/FinCoreMark.jsx';

// Authored platform status for the left panel: what an operator checks before signing in.
const PLATFORM = [
  { name: 'Ledger API', note: 'Operational', uptime: '99.99%', state: 'ok' },
  { name: 'Payments gateway', note: 'Operational', uptime: '99.97%', state: 'ok' },
  { name: 'Reconciliation jobs', note: 'Operational', uptime: '99.92%', state: 'ok' },
  { name: 'Reporting warehouse', note: 'Operational', uptime: '99.88%', state: 'ok' },
  { name: 'Directory sign-in (SSO)', note: 'Maintenance until 04:00 UTC', uptime: '99.41%', state: 'warn' },
];

// 30 days of uptime bars, deterministic so the panel never changes between loads.
const DAYS = Array.from({ length: 30 }, (_, i) => ((i * 7 + 3) % 29 === 0 ? 'warn' : 'ok'));

const FIELD =
  'w-full rounded-md border border-line bg-white px-3.5 py-2.5 text-[15px] text-ink placeholder:text-ink-3 ' +
  'transition-colors hover:border-ink-3 focus:border-pine-800 focus:outline-none focus:ring-2 focus:ring-pine-800/25';

export default function FakeAdminLogin({ onLoginSuccess }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      const loginRes = await fetch('/api/v1/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ username, password }),
      });

      if (loginRes.status === 401 || !loginRes.ok) {
        setError('Invalid credentials or insufficient privileges.');
        return;
      }

      const loginData = await loginRes.json().catch(() => ({}));
      if (!loginData.ok) {
        setError('Invalid credentials or insufficient privileges.');
        return;
      }

      const sessionId = loginData.session_id || '';
      let portalData = null;

      try {
        const dataRes = await fetch('/api/v1/console/overview', {
          method: 'GET',
          credentials: 'include',
        });
        if (dataRes.ok) {
          portalData = await dataRes.json().catch(() => null);
        }
      } catch {
        // Proceed to internal console with baseline host telemetry
      }

      onLoginSuccess({
        sessionId,
        username: username || 'admin',
        portalData,
      });
    } catch {
      setError('Authentication gateway temporarily unavailable. Please retry.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-work font-sans text-ink lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      {/* Left: platform status, the thing an operator reads before signing in */}
      <aside className="on-pine hidden lg:flex flex-col justify-between bg-pine-800 px-14 py-12 text-mist">
        <FinCoreWordmark light tone="lime" />

        <div className="max-w-lg">
          <h1 className="text-[34px] font-bold leading-[1.12] tracking-tight text-white">
            Run the ledger platform with confidence
          </h1>
          <p className="mt-3 max-w-md text-[15px] leading-relaxed text-mist-2">
            Hosts, backups and database access for the FinCore finance systems team.
          </p>

          <section aria-label="Platform status" className="mt-10 rounded-lg border border-white/12 bg-pine-900/60">
            <div className="flex items-center justify-between border-b border-white/12 px-5 py-3.5">
              <h2 className="text-sm font-semibold text-white">Platform status</h2>
              <span className="inline-flex items-center gap-2 text-xs text-mist-2">
                <span className="h-2 w-2 rounded-full bg-lime" aria-hidden="true" />
                Last 30 days
              </span>
            </div>
            <ul>
              {PLATFORM.map((svc) => (
                <li key={svc.name} className="border-b border-white/10 px-5 py-3 last:border-b-0">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-sm font-medium text-white">{svc.name}</span>
                    <span className="tnum text-xs text-mist-2">{svc.uptime}</span>
                  </div>
                  <div className="mt-2 flex h-4 items-end gap-[3px]" aria-hidden="true">
                    {DAYS.map((d, i) => (
                      <span
                        key={i}
                        className={`flex-1 rounded-[1px] ${
                          svc.state === 'warn' && i > 26
                            ? 'h-full bg-[#e9b44c]'
                            : d === 'warn'
                              ? 'h-3/4 bg-lime/55'
                              : 'h-full bg-lime'
                        }`}
                      />
                    ))}
                  </div>
                  <p className={`mt-1.5 text-xs ${svc.state === 'warn' ? 'text-[#f2c66d]' : 'text-mist-2'}`}>
                    {svc.note}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        </div>

        <p className="text-xs text-mist-2">FinCore Financial Technologies Ltd. Internal Operations Gateway v4.18.2</p>
      </aside>

      {/* Right: sign in */}
      <main className="flex min-h-screen flex-col px-5 sm:px-12 lg:min-h-0">
        <div className="pt-6 lg:hidden">
          <FinCoreWordmark />
        </div>

        <div className="flex flex-1 items-center justify-center py-10">
          <div className="w-full max-w-[400px]">
            <h2 className="text-[26px] font-bold tracking-tight">Sign in</h2>
            <p className="mt-1.5 text-[15px] text-ink-2">
              to the Ops Console for <span className="font-mono text-[13px]">prod-fin-srv-01</span>
            </p>

            {error && (
              <div
                role="alert"
                className="mt-6 flex items-start gap-2.5 rounded-md border border-state-bad/30 bg-state-bad/[0.06] px-3.5 py-3 text-sm text-state-bad"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{error}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="mt-7 space-y-5">
              <div>
                <label htmlFor="username" className="mb-1.5 block text-sm font-semibold">
                  Username
                </label>
                <input
                  id="username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="admin or corp\j.smith"
                  className={FIELD}
                />
              </div>

              <div>
                <label htmlFor="password" className="mb-1.5 block text-sm font-semibold">
                  Password
                </label>
                <input
                  id="password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={FIELD}
                />
              </div>

              <button
                type="submit"
                disabled={loading}
                className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-pine-800 px-4 py-3 text-[15px] font-semibold text-white transition-colors hover:bg-pine-700 active:bg-pine-900 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                <span>{loading ? 'Verifying…' : 'Sign in'}</span>
              </button>
            </form>

            <div className="mt-6 flex items-center gap-3 text-xs text-ink-3" aria-hidden="true">
              <span className="h-px flex-1 bg-line" />
              <span>or</span>
              <span className="h-px flex-1 bg-line" />
            </div>

            <button
              type="button"
              onClick={() =>
                setError(
                  'Corporate Okta SSO federation is currently in maintenance window; use local operator credentials.',
                )
              }
              className="mt-6 inline-flex w-full items-center justify-center gap-2 rounded-md border border-line bg-white px-4 py-2.5 text-sm font-semibold transition-colors hover:border-ink-3"
            >
              <KeyRound className="h-4 w-4 text-ink-3" aria-hidden="true" />
              <span>Continue with corporate SSO</span>
            </button>

            <p className="mt-8 text-xs leading-relaxed text-ink-3">
              Administrative sessions and shell commands are recorded under SOC 2 controls. Authorised use only.
            </p>
            <p className="mt-3 text-xs leading-relaxed text-ink-3">
              Locked out or password expired? Contact the IT Service Desk on ext. 4410 or raise a ticket at servicedesk.fincore.internal. This site uses one
              strictly necessary session cookie to keep you signed in.
            </p>
          </div>
        </div>
      </main>
    </div>
  );
}
