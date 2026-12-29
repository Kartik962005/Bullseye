'use client';

import { useEffect, useId, useRef, useState } from 'react';

import { say } from '@/components/site/Say';
import { Window } from '@/components/site/Window';
import { BACKEND } from '@/lib/api';
import {
  accessToken,
  CONSENT_VERSION,
  DEFAULT_SETTINGS,
  disableAlerts,
  EMAIL_TIMES,
  emailPicksNow,
  enableAlerts,
  horizonFrom,
  loadSettings,
  saveSettings,
  signalTypeFor,
  type AlertSettings,
  type Horizon,
  type RiskLevel,
} from '@/lib/daily-picks';
import { useAccount } from './Account';
import { SavedRules } from './SavedRules';

const clock = (time: string) => {
  const [h, m] = time.split(':').map(Number);
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
};
/** Each level is a share of the reader's capital; the same shares stand in the emails. */
const LEVELS: Array<{ value: RiskLevel; label: string }> = [
  { value: 'Conservative', label: '0.5% of my money' },
  { value: 'Balanced', label: '1% of my money' },
  { value: 'Aggressive', label: '2% of my money' },
];
const LISTS: Array<{ value: Horizon; label: string }> = [
  { value: 1, label: 'For the next day' },
  { value: 3, label: 'For 3 days (paused)' },
  { value: 5, label: 'For 5 days (paused)' },
];
const messageOf = (error: unknown) => (error instanceof Error && error.message ? error.message : 'Something went wrong. Please try again.');
const CONFIRM = 'DELETE';

/** The evening email's settings, below them the saved rules, and the account itself. */
export default function AccountWindow({ onClose }: { onClose: () => void }) {
  const { user, settings: loaded, setSettings, signOut } = useAccount();
  const [step, setStep] = useState<'main' | 'consent' | 'delete' | 'deleted'>('main');
  const [saved, setSaved] = useState<AlertSettings | null>(loaded);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const noteId = useId();
  const userId = user?.id;
  const email = user?.email ?? '';

  // Read again on opening: another tab or the unsubscribe link may have changed it.
  const setShared = useRef(setSettings);
  useEffect(() => {
    if (!userId) return;
    let on = true;
    loadSettings(userId)
      .then(found => {
        if (!on) return;
        setSaved(found);
        setShared.current(found);
      })
      .catch(() => on && setFailed(true));
    return () => {
      on = false;
    };
  }, [userId]);

  const run = async (what: string, work: (onSlow: () => void) => Promise<AlertSettings | null>, after: (now: AlertSettings) => string) => {
    if (!saved || busy) return;
    const before = saved;
    setBusy(what);
    setError('');
    setNote('');
    try {
      const answer = await work(() => setNote('Waking the server. This can take up to a minute.'));
      const now = answer ? { ...DEFAULT_SETTINGS, ...answer, email_time: String(answer.email_time ?? before.email_time).slice(0, 5) } : before;
      setSaved(now);
      setSettings(now);
      setNote(after(now));
    } catch (problem) {
      setSaved(before);
      setNote('');
      setError(messageOf(problem));
    } finally {
      setBusy('');
    }
  };

  const onText = (now: AlertSettings) => `On. The email leaves at ${clock(now.email_time)} on trading days.`;
  const turnOn = () => run('switch', slow => enableAlerts(email, { ...saved!, daily_stock_email_enabled: true }, slow), onText);
  const change = (part: Partial<AlertSettings>) => {
    const wanted = { ...saved!, ...part };
    setSaved(wanted);
    void run('save', slow => saveSettings(email, wanted, slow), () => 'Saved.');
  };
  const flip = () => {
    if (!saved || busy) return;
    if (saved.daily_stock_email_enabled) void run('switch', disableAlerts, () => 'The evening email is off.');
    else if (!saved.consent_accepted_at || saved.consent_version !== CONSENT_VERSION) setStep('consent');
    else void turnOn();
  };

  if (step === 'delete' || step === 'deleted')
    return <DeleteStep email={email} done={step === 'deleted'} onBack={() => setStep('main')} onDeleted={() => setStep('deleted')} onClose={onClose} />;

  if (step === 'consent')
    return (
      <Window title="Before you turn it on" onClose={onClose}>
        <ul className="dots">
          <li>The calls are made by a model from past prices.</li>
          <li>Returns are not guaranteed, and past results do not predict future ones.</li>
          <li>You can turn the email off, or unsubscribe from it, at any time.</li>
        </ul>
        <div className="row2">
          <button
            type="button"
            className="btn"
            onClick={() => {
              setStep('main');
              void turnOn();
            }}
          >
            I understand, turn it on
          </button>
          <button type="button" className="lk" onClick={() => setStep('main')}>
            Not now
          </button>
        </div>
      </Window>
    );

  const on = Boolean(saved?.daily_stock_email_enabled);
  const horizon = horizonFrom(saved?.signal_type);
  return (
    <Window title="Your evening email" onClose={onClose}>
      {!saved ? (
        <p role="status">{failed ? 'Your settings did not load. Close this and open it again in a moment.' : 'Reading your settings…'}</p>
      ) : (
        <>
          <div className="set">
            <span id={noteId}>
              <b>Send me the calls</b>
              <small>After the close on each trading day, with how the day’s calls ended.</small>
            </span>
            <button type="button" role="switch" className="sw" aria-checked={on} aria-labelledby={noteId} aria-disabled={Boolean(busy)} onClick={flip}>
              <i />
            </button>
          </div>
          {on && (
            <>
              <label className="set">
                <b>When</b>
                <select value={saved.email_time} disabled={Boolean(busy)} onChange={event => change({ email_time: event.target.value })}>
                  {[...new Set([...EMAIL_TIMES, saved.email_time])].sort().map(time => (
                    <option key={time} value={time}>
                      {clock(time)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="set">
                <b>Most I accept losing on one call</b>
                <select value={saved.risk_level} disabled={Boolean(busy)} onChange={event => change({ risk_level: event.target.value as RiskLevel })}>
                  {LEVELS.map(level => (
                    <option key={level.value} value={level.value}>
                      {level.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="set">
                <b>Which calls</b>
                <select value={horizon} disabled={Boolean(busy)} onChange={event => change({ signal_type: signalTypeFor(Number(event.target.value) as Horizon) })}>
                  {LISTS.map(list => (
                    <option key={list.value} value={list.value}>
                      {list.label}
                    </option>
                  ))}
                </select>
              </label>
              {horizon !== 1 && <p className="fine">These lists stay empty until they test well enough. The next-day list is the one that does.</p>}
            </>
          )}
          <p role="status" className="note2">
            {error ? <span className="bad">{error}</span> : note}
          </p>
          <button
            type="button"
            className="btn2"
            disabled={Boolean(busy)}
            onClick={() =>
              void run(
                'now',
                async slow => {
                  await emailPicksNow(horizon, saved.risk_level, slow);
                  return null;
                },
                () => `Sent to ${email}.`,
              )
            }
          >
            {busy === 'now' ? 'Sending…' : 'Email me the latest calls now'}
          </button>
        </>
      )}
      {saved && userId && <SavedRules userId={userId} emails={on} />}
      <div className="acct">
        <p>
          Signed in as <b>{email || 'your account'}</b>
        </p>
        <div className="row2">
          <button
            type="button"
            className="lk"
            onClick={() => {
              void signOut().then(() => say('Signed out.'));
              onClose();
            }}
          >
            Sign out
          </button>
          <button type="button" className="lk" onClick={() => setStep('delete')}>
            Delete account and data
          </button>
        </div>
      </div>
    </Window>
  );
}

/** Typing the word keeps a stray tap from wiping someone's alerts and history. */
function DeleteStep({ email, done, onBack, onDeleted, onClose }: { email: string; done: boolean; onBack: () => void; onDeleted: () => void; onClose: () => void }) {
  const { signOut } = useAccount();
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const sure = typed.trim().toUpperCase() === CONFIRM;

  const remove = async () => {
    if (!sure || busy) return;
    setBusy(true);
    setError('');
    try {
      const token = await accessToken();
      if (!token) throw new Error('Your session has expired. Sign in again, then delete your account.');
      const response = await fetch(`${BACKEND}/api/v1/account`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body?.detail || 'Your account could not be deleted right now. Please try again in a minute.');
      onDeleted();
      await signOut();
    } catch (problem) {
      setError(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };

  if (done)
    return (
      <Window title="Your account is deleted" onClose={onClose}>
        <p>Your alerts, saved rules, Ask chats and email settings have been removed, and you have been signed out.</p>
      </Window>
    );
  return (
    <Window title="Delete your account?" onClose={onClose} busy={busy}>
      <p>
        This permanently removes {email ? <b>{email}</b> : 'your account'} and everything saved with it: price alerts and their history, saved rules, Ask
        chats, the evening email’s settings and the record of emails sent.
      </p>
      <p>It cannot be undone. You can sign up again later with the same email.</p>
      <form
        onSubmit={event => {
          event.preventDefault();
          void remove();
        }}
      >
        <div className="fl2">
          <label htmlFor="del-word">Type {CONFIRM} to confirm</label>
          <input id="del-word" value={typed} onChange={event => setTyped(event.target.value)} autoComplete="off" autoCapitalize="characters" spellCheck={false} />
        </div>
        {error && (
          <p role="alert" className="bad">
            {error}
          </p>
        )}
        <div className="row2">
          <button type="button" className="btn" onClick={onBack} disabled={busy}>
            Keep my account
          </button>
          <button type="submit" className="lk bad" disabled={!sure || busy}>
            {busy ? 'Deleting…' : 'Delete account'}
          </button>
        </div>
      </form>
    </Window>
  );
}
