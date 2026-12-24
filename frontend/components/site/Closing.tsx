'use client';

import Link from 'next/link';
import { useState } from 'react';

import { useAccount } from '@/components/account/Account';

export const SEBI = 'Research, not investment advice. Bullseye is not SEBI-registered.';

const clock = (time: string) => {
  const [h, m] = time.split(':').map(Number);
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
};

/** The small print and the last links; on its own under pages that need the room. */
export function Foot() {
  const { user, signIn, openEmails } = useAccount();
  return (
    <footer className="wrap ft">
      <p>
        {SEBI} Selling shares you do not own can lose more than you put in. Prices come from Yahoo Finance and can be late or wrong. Bullseye uses no ad or tracking cookies.
      </p>
      <p className="fl">
        <Link href="/privacy">Privacy</Link>
        <Link href="/terms">Terms</Link>
        <button type="button" onClick={() => (user ? openEmails() : signIn())}>
          {user ? 'Account' : 'Sign in'}
        </button>
      </p>
    </footer>
  );
}

/** The end of a page: the line comes to rest, and the evening email is offered. */
export function Closing() {
  const { user, settings, openEmails } = useAccount();
  const [email, setEmail] = useState('');
  const on = Boolean(user && settings?.daily_stock_email_enabled);
  return (
    <section className="end" id="email">
      <div className="flat" aria-hidden="true">
        <i />
      </div>
      <div className="wrap two">
        <h2>
          The evening’s calls,
          <br />
          by email
        </h2>
        <div>
          <p>One email after the market closes, with the plan for each share and how the day’s calls ended.</p>
          {user ? (
            <>
              <button type="button" className="btn mb" onClick={() => openEmails()}>
                {on ? 'Change or stop it' : 'Turn it on'}
              </button>
              <p className="sent">{settings ? (on ? `Yours is on. It leaves at ${clock(settings.email_time)} on trading days.` : 'Yours is off.') : ''}</p>
            </>
          ) : (
            <form
              className="mail"
              onSubmit={event => {
                event.preventDefault();
                openEmails(email.trim());
              }}
            >
              <label className="vh" htmlFor="em">
                Email address
              </label>
              <input id="em" type="email" required autoComplete="email" placeholder="you@example.com" value={email} onChange={event => setEmail(event.target.value)} />
              <button className="btn" type="submit">
                Send it to me
              </button>
            </form>
          )}
        </div>
      </div>
      <Foot />
    </section>
  );
}
