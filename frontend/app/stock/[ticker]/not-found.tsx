'use client';

import { useParams } from 'next/navigation';

import { Alone } from '@/components/site/Alone';
import { Go } from '@/components/site/travel';

export default function NoSuchShare() {
  const { ticker = '' } = useParams<{ ticker?: string }>();
  const code = decodeURIComponent(ticker)
    .replace(/\.(NS|BO)$/i, '')
    .toUpperCase();
  return (
    <Alone
      title={/^[A-Z0-9&-]{1,15}$/.test(code) ? `We have no share called ${code}` : 'We have no such share'}
      actions={
        <>
          <Go className="btn" href="/screens">
            Find a share
          </Go>
          <Go className="lk" href="/">
            See tonight’s calls
          </Go>
        </>
      }
    >
      Bullseye covers the shares listed on NSE, some from BSE and the best-known American ones. Try the company’s name.
    </Alone>
  );
}
