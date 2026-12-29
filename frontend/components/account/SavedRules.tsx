'use client';

import { useState } from 'react';
import useSWR from 'swr';

import { BACKEND } from '@/lib/api';
import { authHeaders } from './Account';

type Rule = { id: string; name: string; rule?: string | null };

const read = async (): Promise<Rule[]> => {
  const response = await fetch(`${BACKEND}/api/v1/strategies`, { headers: await authHeaders(), cache: 'no-store' });
  if (!response.ok) throw new Error('The rules did not load.');
  return (await response.json()).strategies ?? [];
};

/** The rules someone saved in Ask, each with a way to stop it. Someone without one sees nothing here. */
export function SavedRules({ userId, emails }: { userId: string; emails: boolean }) {
  const { data: rules, mutate } = useSWR(['saved-rules', userId], read, { revalidateOnFocus: false });
  const [going, setGoing] = useState('');
  const [failed, setFailed] = useState(false);
  if (!rules?.length) return null;

  const remove = async (rule: Rule) => {
    if (going) return;
    setGoing(rule.id);
    setFailed(false);
    try {
      const response = await fetch(`${BACKEND}/api/v1/strategies/${encodeURIComponent(rule.id)}`, { method: 'DELETE', headers: await authHeaders() });
      if (!response.ok) throw new Error();
      await mutate(rules.filter(other => other.id !== rule.id), { revalidate: false });
    } catch {
      setFailed(true);
    } finally {
      setGoing('');
    }
  };

  return (
    <section className="acct">
      <h3>Rules you saved</h3>
      <p className="fine">{emails ? 'On days when shares fit one, you get an email about it.' : 'These emails are only sent while the calls above are switched on.'}</p>
      <ul>
        {rules.map(rule => (
          <li key={rule.id} className="set">
            <span>
              <b>{rule.name}</b>
              {rule.rule && <small>{rule.rule}</small>}
            </span>
            <button type="button" className="lk" disabled={Boolean(going)} onClick={() => void remove(rule)}>
              {going === rule.id ? 'Removing' : 'Remove'}
              <span className="vh"> the rule {rule.name}</span>
            </button>
          </li>
        ))}
      </ul>
      {failed && (
        <p role="alert" className="bad">
          It could not be removed. Try again in a moment.
        </p>
      )}
    </section>
  );
}
