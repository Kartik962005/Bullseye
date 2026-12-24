'use client';

import useSWRImmutable from 'swr/immutable';

import { openMarket, type Market, type MarketFile } from './market';

let loading: Promise<Market> | null = null;

/** The whole market table, fetched once a visit, the first time something asks for it. */
export function loadMarket(): Promise<Market> {
  loading ??= fetch('/api/market')
    .then(response => {
      if (!response.ok) throw new Error('The market table did not load.');
      return response.json() as Promise<MarketFile>;
    })
    .then(openMarket)
    .catch(error => {
      loading = null; // so the next search tries again
      throw error;
    });
  return loading;
}

/** Loads the table once `wanted` is true, and keeps it for the visit. */
export function useMarket(wanted = true) {
  const { data, error, mutate } = useSWRImmutable<Market>(wanted ? 'market-table' : null, loadMarket, { shouldRetryOnError: false });
  return { market: data, failed: Boolean(error) && !data, retry: () => void mutate() };
}
