'use client';

import useSWR from 'swr';

import { openMarket, type Market, type MarketFile } from './market';

const KEEP = 30 * 60_000;
let loaded: { at: number; market: Promise<Market> } | null = null;

/** The whole market table, fetched the first time something asks for it. */
export function loadMarket(): Promise<Market> {
  if (loaded && Date.now() - loaded.at < KEEP) return loaded.market;
  const market = fetch('/api/market')
    .then(response => {
      if (!response.ok) throw new Error('The market table did not load.');
      return response.json() as Promise<MarketFile>;
    })
    .then(openMarket);
  loaded = { at: Date.now(), market };
  market.catch(() => (loaded = null)); // so the next search tries again
  return market;
}

/** Loads the table once `wanted` is true. It stays as it is while you look at it; a tab that
 *  you come back to after half an hour asks again, or it would show yesterday's prices. */
export function useMarket(wanted = true) {
  const { data, error, mutate } = useSWR<Market>(wanted ? 'market-table' : null, loadMarket, {
    shouldRetryOnError: false,
    revalidateIfStale: false,
    revalidateOnReconnect: false,
    focusThrottleInterval: KEEP,
  });
  return { market: data, failed: Boolean(error) && !data, retry: () => void mutate() };
}
