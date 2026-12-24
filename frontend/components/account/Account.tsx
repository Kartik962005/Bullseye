'use client';

import dynamic from 'next/dynamic';
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';

import { say } from '@/components/site/Say';
import { loadSettings, type AlertSettings } from '@/lib/daily-picks';
import { getSharedSupabaseClient } from '@/lib/supabase-browser';
import { attachUtmToUser, captureUtm } from '@/lib/utm';

// Who is signed in, their evening-email settings, and the two windows that go
// with them. The sign-in library is only loaded for someone who has a session
// here, comes back from signing in, or asks to sign in.

const SignIn = dynamic(() => import('./SignIn'), { ssr: false });
const AccountWindow = dynamic(() => import('./AccountWindow'), { ssr: false });

const URL_ = process.env.NEXT_PUBLIC_SUPABASE_URL;
const KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
/** What to open once someone is back from Google. Lasts as long as the tab. */
const NEXT_KEY = 'bullseye-next';

export type User = { id: string; email?: string | null; user_metadata?: Record<string, unknown> };
export type SignInAsk = { mode?: 'in' | 'up'; email?: string; next?: 'emails' };

type Account = {
  /** False until it is known whether someone is signed in. */
  ready: boolean;
  user: User | null;
  /** The evening-email settings, once read. */
  settings: AlertSettings | null;
  setSettings: (settings: AlertSettings) => void;
  signIn: (ask?: SignInAsk) => void;
  /** Opens the evening-email and account window, or sign-in first. */
  openEmails: (email?: string) => void;
  signOut: () => Promise<void>;
};

const Context = createContext<Account | null>(null);

export function useAccount(): Account {
  const account = useContext(Context);
  if (!account) throw new Error('useAccount needs an AccountProvider around it.');
  return account;
}

/** The sign-in client, or null on a deployment without one. */
export const signInClient = async () => (URL_ && KEY ? getSharedSupabaseClient(URL_, KEY) : null);

const nameOf = (user: User) =>
  String(user.user_metadata?.full_name || user.user_metadata?.name || user.email?.split('@')[0] || '').trim();

function mayBeSignedIn() {
  const { search, hash } = window.location;
  if (/[?&#](code|access_token|error_description)=/.test(search + hash)) return true;
  try {
    return Object.keys(localStorage).some(key => /^sb-.+-auth-token/.test(key));
  } catch {
    return false;
  }
}

// Looked up once, when the page opens; null while the server's page is taken over.
let expected: boolean | null = null;
const never = () => () => {};
const isExpected = () => (expected ??= Boolean(URL_ && KEY) && mayBeSignedIn());

/** The header that tells the backend who is asking; empty for a visitor. */
export async function authHeaders(): Promise<Record<string, string>> {
  const sb = mayBeSignedIn() ? await signInClient() : null;
  const token = sb ? (await sb.auth.getSession()).data?.session?.access_token : null;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

const remember = (next: string | null) => {
  try {
    if (next) sessionStorage.setItem(NEXT_KEY, next);
    else sessionStorage.removeItem(NEXT_KEY);
  } catch {
    /* storage blocked: the window simply has to be opened again */
  }
};

export function AccountProvider({ children }: { children: ReactNode }) {
  const returning = useSyncExternalStore<boolean | null>(never, isExpected, () => null);
  const [settled, setSettled] = useState(false);
  const [called, setCalled] = useState(false);
  const ready = settled || returning === false;
  const listening = returning === true || called;
  const [user, setUser] = useState<User | null>(null);
  const [settings, setSettings] = useState<AlertSettings | null>(null);
  const [ask, setAsk] = useState<SignInAsk | null>(null);
  const [accountOpen, setAccountOpen] = useState(false);
  const known = useRef<string | null>(null);
  const next = useRef<SignInAsk['next']>(undefined);

  useEffect(() => {
    captureUtm();
    const back = window.location.search + window.location.hash;
    if (/[?&#]error_description=/.test(back)) {
      // Turned back on Google's page, or an old link from an email. Said a moment
      // later, when the page is up and its message line is listening.
      const said = /error_code=otp_expired/.test(back)
        ? 'That link has expired or was used already. Try signing in, or create the account again.'
        : 'That sign-in was not finished. You can try again whenever you like.';
      window.setTimeout(() => say(said), 600);
      window.history.replaceState(window.history.state, '', window.location.pathname);
    } else if (/[?&#](code|access_token)=/.test(back)) {
      try {
        if (sessionStorage.getItem(NEXT_KEY) === 'emails') next.current = 'emails';
      } catch {
        /* nothing to continue */
      }
    }
  }, []);

  useEffect(() => {
    if (!listening) return;
    let on = true;
    let stop: (() => void) | undefined;
    const arrive = (now: User | null, welcome: boolean) => {
      if (!on) return;
      setUser(now);
      setSettled(true);
      // The library repeats "signed in" when a tab is shown again; only a change counts.
      if (known.current === (now?.id ?? null)) return;
      known.current = now?.id ?? null;
      if (!now) {
        setSettings(null);
        return;
      }
      setAsk(null);
      loadSettings(now.id)
        .then(found => on && setSettings(found))
        .catch(() => {});
      if (!welcome) return;
      void signInClient().then(sb => sb && attachUtmToUser(sb, now));
      if (next.current === 'emails') setAccountOpen(true);
      else say(nameOf(now) ? `Signed in. Hello, ${nameOf(now)}.` : 'Signed in.');
      next.current = undefined;
      remember(null);
    };
    const back = /[?&#](code|access_token)=/.test(window.location.search + window.location.hash);
    signInClient()
      .then(async sb => {
        if (!sb || !on) return;
        const { data } = await sb.auth.getSession();
        arrive(data?.session?.user ?? null, back);
        const listener = sb.auth.onAuthStateChange((event, session) => {
          if (event !== 'INITIAL_SESSION') arrive(session?.user ?? null, event === 'SIGNED_IN');
        });
        stop = () => listener.data.subscription.unsubscribe();
        if (!on) stop();
      })
      .catch(() => on && setSettled(true));
    return () => {
      on = false;
      stop?.();
    };
  }, [listening]);

  const signIn = useCallback((wanted: SignInAsk = {}) => {
    next.current = wanted.next;
    remember(wanted.next ?? null);
    setCalled(true);
    setAsk(wanted);
  }, []);

  const openEmails = useCallback(
    (email?: string) => {
      if (known.current) setAccountOpen(true);
      else signIn({ mode: email ? 'up' : 'in', email, next: 'emails' });
    },
    [signIn],
  );

  const signOut = useCallback(async () => {
    const sb = await signInClient();
    await sb?.auth.signOut();
    known.current = null;
    setUser(null);
    setSettings(null);
  }, []);

  // The evening email links to /?alerts=1.
  const linked = useRef(false);
  useEffect(() => {
    if (!ready || linked.current) return;
    linked.current = true;
    const url = new URL(window.location.href);
    if (url.searchParams.get('alerts') !== '1') return;
    url.searchParams.delete('alerts');
    window.history.replaceState(window.history.state, '', url);
    window.setTimeout(openEmails, 0);
  }, [ready, openEmails]);

  const value = useMemo(
    () => ({ ready, user, settings, setSettings, signIn, openEmails, signOut }),
    [ready, user, settings, signIn, openEmails, signOut],
  );

  return (
    <Context.Provider value={value}>
      {children}
      {ask && !user && <SignIn ask={ask} onClose={() => setAsk(null)} />}
      {accountOpen && <AccountWindow onClose={() => setAccountOpen(false)} />}
    </Context.Provider>
  );
}
