'use client';

import { useId, useSyncExternalStore } from 'react';

import { DEFAULT_RISK, RISKS } from '@/lib/tonight';
import { clamp, rupees } from '@/lib/ui';
import { LessIcon, MoreIcon } from './Icons';
import { Num } from './Num';

// The most a reader accepts losing on one call. It is shared by the home page
// and the share pages, and kept only while the site stays open.

let amount = DEFAULT_RISK;
const listeners = new Set<() => void>();
const subscribe = (changed: () => void) => {
  listeners.add(changed);
  return () => void listeners.delete(changed);
};
const next = (from: number, step: -1 | 1) => RISKS[clamp(RISKS.indexOf(from) + step, 0, RISKS.length - 1)];

export const useAmount = () =>
  useSyncExternalStore(
    subscribe,
    () => amount,
    () => DEFAULT_RISK,
  );

export function Stepper() {
  const now = useAmount();
  const id = useId();
  const button = (step: -1 | 1) => (
    <button
      type="button"
      aria-label={step < 0 ? 'Less' : 'More'}
      aria-disabled={next(now, step) === now}
      onClick={() => {
        amount = next(amount, step);
        listeners.forEach(changed => changed());
      }}
    >
      {step < 0 ? <LessIcon /> : <MoreIcon />}
    </button>
  );
  return (
    <div className="amt">
      <span id={id}>Most you accept losing</span>
      <span className="stp" role="group" aria-labelledby={id}>
        {button(-1)}
        <Num value={rupees(now)} />
        {button(1)}
      </span>
    </div>
  );
}
