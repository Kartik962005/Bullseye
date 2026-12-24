'use client';

import { useEffect } from 'react';

import { tidyStorage } from '@/lib/tidy';

// The market server sleeps when nobody has used it for a while. The first visit
// wakes it quietly, so that a share page opened next does not have to wait.
const PING = '/api/backend/api/v1/health';
const ASLEEP = new Set([502, 503, 504]);

export function Warmup() {
  useEffect(tidyStorage, []);
  useEffect(() => {
    let timer = 0;
    let tries = 0;
    let on = true;
    const ping = async () => {
      tries += 1;
      try {
        const response = await fetch(PING, { cache: 'no-store', signal: AbortSignal.timeout(10_000) });
        if (!ASLEEP.has(response.status)) return;
      } catch {
        /* still asleep */
      }
      if (on && tries < 30) timer = window.setTimeout(ping, 4000);
    };
    void ping();
    return () => {
      on = false;
      window.clearTimeout(timer);
    };
  }, []);
  return null;
}
