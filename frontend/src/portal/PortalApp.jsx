import React, { useCallback, useEffect, useState } from 'react';
import FakeAdminLogin from '@/pages/FakeAdminLogin.jsx';
import FakeInternalPortal from '@/pages/FakeInternalPortal.jsx';
import FakeTerminal from '@/pages/FakeTerminal.jsx';

function readRoute() {
  const path = window.location.pathname.replace(/\/+$/, '') || '/';
  return { path, search: window.location.search };
}

export default function PortalApp() {
  const [route, setRoute] = useState(readRoute);
  const [portalSession, setPortalSession] = useState(null);
  const [checkingSession, setCheckingSession] = useState(() => readRoute().path !== '/terminal');

  useEffect(() => {
    const onPopState = () => setRoute(readRoute());
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  // Restore authenticated portal session across reloads if the HttpOnly cookie is still valid.
  useEffect(() => {
    if (route.path === '/terminal' || portalSession) {
      setCheckingSession(false);
      return;
    }
    let cancelled = false;
    fetch('/api/v1/console/overview', { method: 'GET', credentials: 'include' })
      .then(async (res) => {
        if (!res.ok || cancelled) return;
        const data = await res.json().catch(() => null);
        if (data && !cancelled) {
          setPortalSession({
            sessionId: data.session_id || '',
            username: 'admin',
            portalData: data,
          });
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setCheckingSession(false);
      });
    return () => {
      cancelled = true;
    };
  }, [route.path, portalSession]);

  const navigate = useCallback((to) => {
    window.history.pushState(null, '', to);
    setRoute(readRoute());
  }, []);

  const handleLoginSuccess = useCallback(({ sessionId, username, portalData }) => {
    setPortalSession({ sessionId, username, portalData });
  }, []);

  const handleSignOut = useCallback(async () => {
    try {
      await fetch('/api/v1/auth/logout', { method: 'POST', credentials: 'include' });
    } catch {
      // Clear local UI state even if network request fails
    }
    setPortalSession(null);
    navigate('/admin');
  }, [navigate]);

  if (route.path === '/terminal') {
    return (
      <FakeTerminal
        onBackToConsole={() => navigate('/admin')}
      />
    );
  }

  if (checkingSession) {
    return (
      <div className="min-h-screen bg-work text-ink-3 flex items-center justify-center font-sans text-sm" role="status">
        Restoring your session…
      </div>
    );
  }

  if (portalSession) {
    return (
      <FakeInternalPortal
        sessionId={portalSession.sessionId}
        username={portalSession.username}
        portalData={portalSession.portalData}
        onOpenTerminal={(sid) =>
          navigate(`/terminal?sid=${encodeURIComponent(sid)}`)
        }
        onSignOut={handleSignOut}
      />
    );
  }

  return <FakeAdminLogin onLoginSuccess={handleLoginSuccess} />;
}
