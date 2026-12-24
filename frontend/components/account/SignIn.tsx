'use client';

import Link from 'next/link';
import { useState } from 'react';

import { Window } from '@/components/site/Window';
import { signInClient, type SignInAsk } from './Account';
import { Turnstile, TURNSTILE_SITE_KEY } from './Turnstile';

const messageOf = (error: unknown, otherwise: string) => (error instanceof Error && error.message ? error.message : otherwise);
const NOT_SET_UP = 'Sign-in is not configured for this deployment yet.';

/** Sign in, or make an account, with Google or an email address. */
export default function SignIn({ ask, onClose }: { ask: SignInAsk; onClose: () => void }) {
  const [mode, setMode] = useState(ask.mode ?? 'in');
  const [email, setEmail] = useState(ask.email ?? '');
  const [password, setPassword] = useState('');
  const [shown, setShown] = useState(false);
  const [wrong, setWrong] = useState<{ email?: string; password?: string }>({});
  const [error, setError] = useState('');
  const [done, setDone] = useState('');
  const [busy, setBusy] = useState(false);
  const [captcha, setCaptcha] = useState<string | null>(null);
  // A check can be used once; a new key draws a fresh one.
  const [captchaKey, setCaptchaKey] = useState(0);
  const joining = mode === 'up';

  const withGoogle = async () => {
    setBusy(true);
    setError('');
    try {
      const sb = await signInClient();
      if (!sb) throw new Error(NOT_SET_UP);
      const { error: refused } = await sb.auth.signInWithOAuth({ provider: 'google', options: { redirectTo: `${window.location.origin}/` } });
      if (refused) throw refused;
    } catch (problem) {
      setError(messageOf(problem, 'Google sign-in failed. Please try again.'));
      setBusy(false);
    }
  };

  const withEmail = async () => {
    const address = email.trim();
    const found: typeof wrong = {};
    if (!address) found.email = 'Enter your email address.';
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(address)) found.email = 'That email address does not look right.';
    if (!password) found.password = 'Enter your password.';
    else if (joining && password.length < 8) found.password = 'Use at least 8 characters.';
    setWrong(found);
    setError('');
    setDone('');
    if (found.email || found.password) {
      document.getElementById(found.email ? 'si-email' : 'si-password')?.focus();
      return;
    }
    if (TURNSTILE_SITE_KEY && !captcha) {
      setError('Please wait for the check above to finish, then try again.');
      return;
    }
    setBusy(true);
    try {
      const sb = await signInClient();
      if (!sb) throw new Error(NOT_SET_UP);
      const details = { email: address, password, options: captcha ? { captchaToken: captcha } : undefined };
      const { data, error: refused } = joining ? await sb.auth.signUp(details) : await sb.auth.signInWithPassword(details);
      if (refused) throw refused;
      // Once there is a session the account provider closes this window.
      if (joining && !data?.session) setDone('Your account is made. Open the link we just emailed you, then come back.');
    } catch (problem) {
      setError(messageOf(problem, 'That did not work. Please try again.'));
    } finally {
      setBusy(false);
      if (TURNSTILE_SITE_KEY) {
        setCaptcha(null);
        setCaptchaKey(key => key + 1);
      }
    }
  };

  return (
    <Window title={joining ? 'Create your account' : 'Sign in to Bullseye'} onClose={onClose}>
      <p>
        {ask.next === 'emails'
          ? 'The evening email needs an account, so that you can change or stop it at any time.'
          : 'An account keeps your alerts, your questions and the evening email. Everything else works without one.'}
      </p>
      <button type="button" className="btn2" onClick={withGoogle} disabled={busy}>
        <svg viewBox="0 0 24 24" aria-hidden="true" stroke="none">
          <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" />
          <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" />
          <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" />
          <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" />
        </svg>
        Continue with Google
      </button>
      <form
        noValidate
        onSubmit={event => {
          event.preventDefault();
          void withEmail();
        }}
      >
        <div className="fl2">
          <label htmlFor="si-email">Email</label>
          <input
            id="si-email"
            type="email"
            inputMode="email"
            autoComplete="email"
            value={email}
            onChange={event => {
              setEmail(event.target.value);
              setWrong(found => ({ ...found, email: undefined }));
            }}
            aria-invalid={Boolean(wrong.email)}
            aria-describedby={wrong.email ? 'si-email-x' : undefined}
          />
          {wrong.email && (
            <p id="si-email-x" className="bad">
              {wrong.email}
            </p>
          )}
        </div>
        <div className="fl2">
          <label htmlFor="si-password">
            Password{joining && <small> (at least 8 characters)</small>}
          </label>
          <div className="pw">
            <input
              id="si-password"
              type={shown ? 'text' : 'password'}
              autoComplete={joining ? 'new-password' : 'current-password'}
              value={password}
              onChange={event => {
                setPassword(event.target.value);
                setWrong(found => ({ ...found, password: undefined }));
              }}
              aria-invalid={Boolean(wrong.password)}
              aria-describedby={wrong.password ? 'si-password-x' : undefined}
            />
            <button type="button" onClick={() => setShown(value => !value)} aria-pressed={shown} aria-label={shown ? 'Hide password' : 'Show password'}>
              {shown ? 'Hide' : 'Show'}
            </button>
          </div>
          {wrong.password && (
            <p id="si-password-x" className="bad">
              {wrong.password}
            </p>
          )}
        </div>
        <Turnstile key={captchaKey} onToken={setCaptcha} />
        {error && (
          <p role="alert" className="bad">
            {error}
          </p>
        )}
        {done && (
          <p role="status" className="up">
            {done}
          </p>
        )}
        <button type="submit" className="btn" disabled={busy}>
          {busy ? 'One moment…' : joining ? 'Create account' : 'Sign in'}
        </button>
      </form>
      <button
        type="button"
        className="lk"
        onClick={() => {
          setMode(joining ? 'in' : 'up');
          setWrong({});
          setError('');
          setDone('');
        }}
      >
        {joining ? 'I have an account' : 'Create an account'}
      </button>
      <p className="fine">
        By going on you accept the <Link href="/terms" onClick={onClose}>terms</Link> and the <Link href="/privacy" onClick={onClose}>privacy policy</Link>. Bullseye is research, not
        investment advice, and is not SEBI-registered.
      </p>
    </Window>
  );
}
