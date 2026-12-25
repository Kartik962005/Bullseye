import { isBuilding } from '@/lib/server/backend';
import { marketFile } from '@/lib/server/market';

// The market table for search and the Stocks page. It is kept like a page, and
// thrown away together with the pages when the table changes, so what a page
// shows first and what the browser then loads are always of the same day.
export const dynamic = 'force-static';
export const revalidate = 1800;

export async function GET() {
  try {
    return Response.json(await marketFile());
  } catch (error) {
    // A failure later on keeps the last good answer; only a build has to go on without one.
    if (!isBuilding()) throw error;
    console.error('[market]', error);
    return Response.json({ error: 'The market table did not load. Please try again in a minute.' }, { status: 503 });
  }
}
