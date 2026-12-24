import { marketFile } from '@/lib/server/market';

// The market table for search and the Stocks page. The table itself is cached
// on the server; these headers let the CDN answer most visitors.
export const dynamic = 'force-dynamic';

export async function GET() {
  try {
    return Response.json(await marketFile(), {
      headers: { 'Cache-Control': 'public, max-age=300, s-maxage=1800, stale-while-revalidate=86400' },
    });
  } catch (error) {
    console.error('[market]', error);
    return Response.json({ error: 'The market table did not load. Please try again in a minute.' }, { status: 503, headers: { 'Cache-Control': 'no-store' } });
  }
}
