import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { cache } from 'react';

import { SharePage } from '@/components/share/SharePage';
import { hueCss } from '@/lib/hues';
import { getShare, getTonightForShare } from '@/lib/server/share';
import { pageMetadata } from '@/lib/site';
import { passedOver } from '@/lib/tonight';

type Props = { params: Promise<{ ticker: string }> };

/** The market table changes once a night; prices on the page come from the browser. */
export const revalidate = 3600;
/** Built when first asked for, then kept. */
export const generateStaticParams = () => [];

const shareOf = cache(async (params: Props['params']) => getShare(decodeURIComponent((await params).ticker)));

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const share = await shareOf(params);
  if (!share) return { title: 'No such share' };
  const { name, symbol, ticker, exchange } = share;
  const label = name === symbol ? name : `${name} (${symbol})`;
  return {
    ...pageMetadata({
      title: label,
      description: `Price chart, numbers against similar companies, indicators and accounts of ${label} on ${exchange}. Research, not investment advice.`,
      path: `/stock/${encodeURIComponent(ticker)}`,
    }),
    keywords: [symbol, name, `${symbol} share price`, `${symbol} analysis`],
  };
}

export default async function Page({ params }: Props) {
  const share = await shareOf(params);
  if (!share) notFound();
  const tonight = await getTonightForShare();
  const called = tonight?.calls.some(call => call.symbol === share.symbol) ? tonight : undefined;
  return (
    <>
      {/* The share's colour, there from the first paint. */}
      <style>{`:root{${hueCss(share.hue)}}`}</style>
      <SharePage share={share} first={called} passed={tonight && !called ? passedOver(tonight) : undefined} />
    </>
  );
}
