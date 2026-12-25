import { refreshMarket } from '@/lib/server/market';

// The backend calls this when it has written the stock table, and the next visitor
// sees the new prices. Anyone may call it: all it can do is read the table again.
export const dynamic = 'force-dynamic';

export async function GET() {
  const headers = { 'Cache-Control': 'no-store' };
  try {
    return Response.json({ refreshed: await refreshMarket() }, { headers });
  } catch (error) {
    console.error('[market] refresh', error);
    return Response.json({ error: 'The market table did not load.' }, { status: 503, headers });
  }
}
