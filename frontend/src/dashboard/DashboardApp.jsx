import React, { useCallback, useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import Dashboard from '@/pages/Dashboard.jsx';
import { TrapMark } from '@/components/TrapMark.jsx';
import ThemeSwitch from '@/components/ThemeSwitch.jsx';

function LoginScreen({ onSuccess }) {
  const [token, setToken] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    if (busy || !token) return;
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token }),
      });
      if (res.ok) {
        setToken('');
        onSuccess();
        return;
      }
      if (res.status === 401) setError('Invalid access token.');
      else if (res.status === 429) setError('Too many attempts. Try again later.');
      else setError(`Sign in failed (HTTP ${res.status}).`);
    } catch {
      setError('Network error. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen w-full items-center justify-center bg-deck-900 px-5 font-board text-cloud">
      <div className="absolute right-5 top-5">
        <ThemeSwitch />
      </div>
      <div className="w-full max-w-md">
        <div className="mb-6 flex items-center gap-3">
          <TrapMark className="h-11 w-11" />
          <div className="leading-tight">
            <p className="font-boardc text-2xl font-semibold tracking-tight text-hi">BearTrap Watch</p>
            <p className="text-[15px] text-cloud-2">Defender console</p>
          </div>
        </div>

        {/* The sign-in is a flight strip: cool-white paper, dark ink, amber action */}
        <form onSubmit={submit} className="rounded-md bg-strip p-6 text-strip-ink shadow-[0_18px_40px_-18px_rgba(0,0,0,0.7)]">
          <label className="block text-[15px] font-semibold" htmlFor="access-token">
            Access token
          </label>
          <input
            id="access-token"
            type="password"
            autoComplete="current-password"
            autoFocus
            value={token}
            onChange={(e) => setToken(e.target.value)}
            aria-describedby="token-error"
            className="mt-2 w-full rounded border border-strip-ink2/40 bg-white px-3.5 py-3 font-board text-[15px] text-strip-ink transition-colors hover:border-strip-ink2 focus:border-strip-ink focus:outline-none focus:ring-2 focus:ring-sig-amber"
          />
          <p id="token-error" role="alert" className="mt-2 min-h-[1.5rem] text-[15px] font-medium text-[#b42318]">
            {error}
          </p>
          <button
            type="submit"
            disabled={busy || !token}
            className="mt-2 inline-flex w-full items-center justify-center gap-2 rounded bg-fill-amber px-4 py-3 text-[16px] font-bold text-strip-ink transition-colors hover:brightness-110 active:brightness-95 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
            <span>{busy ? 'Signing in…' : 'Sign in'}</span>
          </button>
        </form>

        <p className="mt-5 text-sm leading-relaxed text-cloud-3">
          The token is the DASH_TOKEN value in the project&apos;s .env file. It is never stored in the browser.
        </p>
      </div>
    </div>
  );
}

export default function DashboardApp() {
  const [auth, setAuth] = useState('checking'); // checking | in | out

  useEffect(() => {
    let cancelled = false;
    fetch('/api/auth/me', { credentials: 'same-origin' })
      .then((res) => {
        if (!cancelled) setAuth(res.ok ? 'in' : 'out');
      })
      .catch(() => {
        if (!cancelled) setAuth('out');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const signOut = useCallback(async () => {
    try {
      await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' });
    } catch {
      // ignore
    }
    setAuth('out');
  }, []);

  const toOut = useCallback(() => setAuth('out'), []);

  if (auth === 'checking') {
    return <div className="h-screen w-screen bg-deck-900" />;
  }
  if (auth === 'out') {
    return <LoginScreen onSuccess={() => setAuth('in')} />;
  }
  return <Dashboard onUnauthorized={toOut} onSignOut={signOut} />;
}
