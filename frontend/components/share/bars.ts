'use client';

import useSWR from 'swr';

import { fetcher } from '@/lib/api';
import type { DayBar } from '@/lib/studies';

/** Price history of a share. The chart and the indicators ask for the same year and share one answer. */
export const useBars = (ticker: string, range: '1d' | '1y' | 'max' | null) =>
  useSWR<DayBar[]>(range ? `/api/v1/chart/${encodeURIComponent(ticker)}?range=${range}` : null, fetcher, {
    refreshInterval: range === '1d' ? 5 * 60_000 : 0,
    revalidateOnFocus: false,
    dedupingInterval: 5 * 60_000,
    errorRetryCount: 3,
  });

/** The day of a bar in India; the server sends UTC times. */
export const dayOf = (iso: string) => new Date(Date.parse(/Z|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`) + 330 * 60000).toISOString().slice(0, 10);
