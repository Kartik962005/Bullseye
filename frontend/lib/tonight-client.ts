'use client';

import { useSyncExternalStore } from 'react';
import useSWR from 'swr';

import { sessionContext } from './daily-picks';
import type { Tonight } from './tonight';

const get = async (url: string): Promise<Tonight> => {
  const response = await fetch(url);
  if (!response.ok) throw new Error('The calls did not load.');
  return response.json();
};

/**
 * Tonight's calls in the browser. A page hands over what the server wrote into
 * it; this checks for a newer list on opening, on coming back to the tab, and
 * every five minutes.
 */
export function useTonight(first?: Tonight, wanted = true) {
  const { data, error } = useSWR<Tonight>(wanted ? '/api/tonight' : null, get, {
    fallbackData: first,
    revalidateOnMount: true,
    refreshInterval: 5 * 60_000,
    dedupingInterval: 30_000,
    shouldRetryOnError: true,
    errorRetryInterval: 20_000,
  });
  return { tonight: data ?? first, failed: Boolean(error) };
}

// The clock, as far as the pages care: which day it is in India and what the
// exchange is doing. It changes at the open, the close and midnight.

type Clock = { today: string; sessionDate: string; phase: ReturnType<typeof sessionContext>['phase']; minutes: number };

let now: Clock | null = null;
const read = (): Clock => {
  const { today, sessionDate, phase, minutes } = sessionContext();
  if (!now || now.today !== today || now.sessionDate !== sessionDate || now.phase !== phase || now.minutes !== minutes) now = { today, sessionDate, phase, minutes };
  return now;
};
const subscribe = (changed: () => void) => {
  const timer = window.setInterval(changed, 30_000);
  document.addEventListener('visibilitychange', changed);
  return () => {
    window.clearInterval(timer);
    document.removeEventListener('visibilitychange', changed);
  };
};

/** The clock in the reader's browser, or null while the server's page is being taken over. */
export const useClock = () => useSyncExternalStore<Clock | null>(subscribe, read, () => null);
