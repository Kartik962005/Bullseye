import type { MetadataRoute } from 'next';
import { sharePath } from '@/lib/market';
import { getMarket } from '@/lib/server/market';
import { SITE_URL } from '@/lib/site';
import { STOCKS } from './stocks';
import { SCREENS, SECTOR_INFO } from './screens/screen-data';

// Every public page: the main sections, each screen and sector, the legal
// pages and one page for each company in the market table.
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const now = new Date();
  const page = (path: string, priority: number, changeFrequency: MetadataRoute.Sitemap[number]['changeFrequency']) => ({
    url: `${SITE_URL}${path}`,
    lastModified: now,
    changeFrequency,
    priority,
  });
  const market = await getMarket().catch(() => null);
  const symbols = market ? market.shares.map(share => share.sym) : STOCKS.filter(stock => stock.exchange === 'NSE').map(stock => stock.symbol);
  return [
    page('/', 1, 'daily'),
    page('/screens', 0.9, 'daily'),
    page('/record', 0.8, 'daily'),
    page('/ask-ai', 0.8, 'weekly'),
    ...SCREENS.map(screen => page(`/screens/${screen.slug}`, 0.7, 'daily')),
    ...Object.keys(SECTOR_INFO).map(sector => page(`/screens/sector/${encodeURIComponent(sector)}`, 0.6, 'daily')),
    page('/privacy', 0.3, 'yearly'),
    page('/terms', 0.3, 'yearly'),
    ...symbols.map(symbol => page(sharePath(symbol), 0.5, 'daily')),
  ];
}
