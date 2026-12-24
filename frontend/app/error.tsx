'use client';

import { useEffect } from 'react';

import { Alone } from '@/components/site/Alone';

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <Alone
      title="This page did not load"
      actions={
        <>
          <button type="button" className="btn" onClick={reset}>
            Try again
          </button>
          {/* A full load, in case the part that broke is shared. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a className="lk" href="/">
            Go to tonight’s calls
          </a>
        </>
      }
    >
      If the server was asleep, it needs a few seconds to wake up. Trying again usually works.
      {error.digest ? ` If it keeps happening, the error number is ${error.digest}.` : ''}
    </Alone>
  );
}
