import { useCallback, useEffect, useState, type ReactNode } from 'react';
import type { Session } from '@supabase/supabase-js';
import { AppContext, type AppData } from './AppContext';
import { ErrorNote, errMsg } from './components';
import { cleanAuthParams, isConfigured, signInWithGoogle, signOut, supabase } from './lib/supabase';
import { getSettings, listAccounts } from './lib/queries';
import { DEFAULT_TZ, isValidTimeZone } from './lib/time';
import type { Account, Settings } from './lib/types';
import { href, useRoute, type Route } from './router';
import Week from './pages/Week';
import Compose from './pages/Compose';
import Approvals from './pages/Approvals';
import Activity from './pages/Activity';
import Failures from './pages/Failures';
import Reports from './pages/Reports';
import SettingsPage from './pages/SettingsPage';

const NAV: { route: Route; label: string }[] = [
  { route: '/', label: 'Week' },
  { route: '/new', label: 'New post' },
  { route: '/approvals', label: 'Approvals' },
  { route: '/failures', label: 'Problems' },
  { route: '/activity', label: 'Activity' },
  { route: '/reports', label: 'Reports' },
  { route: '/settings', label: 'Settings' },
];

type Gate =
  | { state: 'loading' }
  | { state: 'signed_out' }
  | { state: 'not_allowed'; email: string }
  | { state: 'ready'; email: string; settings: Settings; accounts: Account[] }
  | { state: 'error'; message: string };

export default function App() {
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [gate, setGate] = useState<Gate>({ state: 'loading' });

  useEffect(() => {
    if (!isConfigured) return;
    supabase.auth.getSession().then(({ data }) => {
      setSession(data.session);
      cleanAuthParams();
    });
    const { data } = supabase.auth.onAuthStateChange((_event, s) => {
      setSession(s);
      cleanAuthParams();
    });
    return () => data.subscription.unsubscribe();
  }, []);

  const userId = session?.user.id ?? null;
  const email = session?.user.email ?? '';

  const load = useCallback(async () => {
    if (!userId) return;
    try {
      const settings = await getSettings();
      if (!settings) {
        // RLS hides the single settings row from anyone who is not allowlisted.
        setGate({ state: 'not_allowed', email });
        return;
      }
      const accounts = await listAccounts();
      setGate({ state: 'ready', email, settings, accounts });
    } catch (e) {
      setGate({ state: 'error', message: errMsg(e) });
    }
  }, [userId, email]);

  // Re-check only when who is signed in changes, not on every token refresh.
  const signedIn = session === undefined ? undefined : Boolean(session);
  useEffect(() => {
    if (signedIn === undefined) return;
    if (!signedIn) {
      setGate({ state: 'signed_out' });
      return;
    }
    void load();
  }, [signedIn, load]);

  if (!isConfigured) {
    return (
      <Centered>
        <h1>DotPost</h1>
        <p>This dashboard isn't set up yet. Add VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY (see README).</p>
      </Centered>
    );
  }

  switch (gate.state) {
    case 'loading':
      return (
        <Centered>
          <p className="muted">Loading…</p>
        </Centered>
      );
    case 'signed_out':
      return <SignIn />;
    case 'not_allowed':
      return (
        <Centered>
          <h1>Not allowed</h1>
          <p>
            The Google account <strong>{gate.email || 'you signed in with'}</strong> is not allowed to use this
            dashboard.
          </p>
          <p className="muted">Sign in with the owner's Google account instead.</p>
          <button className="btn" onClick={() => void signOut()}>
            Sign out
          </button>
        </Centered>
      );
    case 'error':
      return (
        <Centered>
          <h1>Something went wrong</h1>
          <ErrorNote error={gate.message} />
          <button className="btn" onClick={() => void load()}>
            Try again
          </button>{' '}
          <button className="btn btn-quiet" onClick={() => void signOut()}>
            Sign out
          </button>
        </Centered>
      );
    case 'ready':
      return <Shell gate={gate} reload={load} />;
  }
}

function Shell({ gate, reload }: { gate: Extract<Gate, { state: 'ready' }>; reload: () => Promise<void> }) {
  const route = useRoute();
  const tz = isValidTimeZone(gate.settings.timezone) ? gate.settings.timezone : DEFAULT_TZ;
  const data: AppData = { settings: gate.settings, accounts: gate.accounts, tz, email: gate.email, reload };

  return (
    <AppContext.Provider value={data}>
      <header className="topbar">
        <a className="brand" href={href('/')}>
          <span className="brand-dot" aria-hidden="true" />
          DotPost
        </a>
        <nav className="nav" aria-label="Main">
          {NAV.map((n) => (
            <a key={n.route} href={href(n.route)} className={route === n.route ? 'active' : undefined}>
              {n.label}
            </a>
          ))}
        </nav>
        <button className="btn btn-quiet btn-small signout" onClick={() => void signOut()} title={gate.email}>
          Sign out
        </button>
      </header>
      {gate.settings.paused && (
        <div className="banner">
          Posting is paused. Nothing goes out until you resume it in <a href={href('/settings')}>Settings</a>.
        </div>
      )}
      <main className="main">
        {route === '/' && <Week />}
        {route === '/new' && <Compose />}
        {route === '/approvals' && <Approvals />}
        {route === '/activity' && <Activity />}
        {route === '/failures' && <Failures />}
        {route === '/reports' && <Reports />}
        {route === '/settings' && <SettingsPage />}
      </main>
    </AppContext.Provider>
  );
}

function SignIn() {
  const [error, setError] = useState<string | null>(null);
  return (
    <Centered>
      <h1>
        <span className="brand-dot" aria-hidden="true" /> DotPost
      </h1>
      <p className="muted">Watch, approve and move the posts your agent makes.</p>
      <button
        className="btn btn-primary"
        onClick={() => signInWithGoogle().catch((e) => setError(errMsg(e)))}
      >
        Sign in with Google
      </button>
      <ErrorNote error={error} />
    </Centered>
  );
}

function Centered({ children }: { children: ReactNode }) {
  return (
    <div className="centered">
      <div className="card centered-card">{children}</div>
    </div>
  );
}
