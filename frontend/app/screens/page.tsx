import { Suspense } from 'react';

import { Closing } from '@/components/site/Closing';
import { Lists } from '@/components/stocks/Lists';
import { Stocks, StocksFromUrl } from '@/components/stocks/Stocks';
import { rowOfShare } from '@/lib/columns';
import { sortShares } from '@/lib/find';
import { isBuilding } from '@/lib/server/backend';
import { getMarket } from '@/lib/server/market';

export const revalidate = 3600;

export default async function Page() {
  // A failure later on keeps the last good page; only a build has to go on without the table.
  const market = await getMarket().catch(error => {
    if (isBuilding()) return null;
    throw error;
  });
  const first = market ? sortShares([...market.shares], 'mcap', -1).slice(0, 25).map(rowOfShare) : [];
  const props = { first, shares: market?.shares.length ?? 0, asOf: market?.asOf ?? null };
  return (
    <main id="main" tabIndex={-1}>
      <Suspense fallback={<Stocks {...props} still />}>
        <StocksFromUrl {...props} />
      </Suspense>
      <Lists />
      <Closing />
    </main>
  );
}
