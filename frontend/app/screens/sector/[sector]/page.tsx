import { notFound } from 'next/navigation';

import { Closing } from '@/components/site/Closing';
import { Lists } from '@/components/stocks/Lists';
import { SectorTable } from '@/components/stocks/SectorTable';
import { rowOfShare } from '@/lib/columns';
import { sortShares } from '@/lib/find';
import { hueCss, hueForSector } from '@/lib/hues';
import { getMarket } from '@/lib/server/market';
import { longDay, pct } from '@/lib/ui';
import { LEGACY_SECTORS, median, SECTOR_INFO } from '../../screen-data';

export const revalidate = 3600;
export const generateStaticParams = () => [];

export default async function Page({ params }: { params: Promise<{ sector: string }> }) {
  const raw = decodeURIComponent((await params).sector);
  const sector = LEGACY_SECTORS[raw] ?? raw;
  const info = SECTOR_INFO[sector];
  if (!info) notFound();
  const market = await getMarket();
  const shares = sortShares(market.shares.filter(s => s.sec === sector), 'mcap', -1);
  const year = median(shares.map(s => s.r1y));
  const pe = median(shares.map(s => (s.pe && s.pe > 0 ? s.pe : null)));
  const best = shares.filter(s => (s.mcap ?? 0) > 1000 && s.r1y !== null).sort((a, b) => b.r1y! - a.r1y!)[0];
  return (
    <main id="main" tabIndex={-1}>
      {/* The sector's colour, there from the first paint. */}
      <style>{`:root{${hueCss(hueForSector(sector))}}`}</style>
      <section className="wrap fd">
        <h1>{info.label}</h1>
        <p className="lead">
          {info.examples}.{year !== null ? ` The middle share here moved ${pct(year, 0)} in a year` : ''}
          {year !== null && pe !== null ? ` and trades at ${pe.toFixed(1)} times its earnings.` : year !== null ? '.' : ''}
          {best ? ` The best of those worth over ₹1,000 crore is ${best.name}, ${pct(best.r1y!, 0)}.` : ''}
        </p>
      </section>
      <section className="wrap list">
        <SectorTable rows={shares.map(rowOfShare)} file={`bullseye-${info.label.toLowerCase().replace(/\s+/g, '-')}`} />
        {market.asOf && <p className="note">Prices and ratios are from the close of {longDay(market.asOf)}.</p>}
      </section>
      <Lists />
      <Closing />
    </main>
  );
}
