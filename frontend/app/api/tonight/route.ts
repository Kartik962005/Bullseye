import { getTonight } from '@/lib/server/tonight';

// Tonight's calls for the browser: a page checks here after it opens, so an old
// copy of the page never stands in for the newest list. One answer a minute for
// everyone, which keeps the small backend out of it.
export const dynamic = 'force-dynamic';
export const maxDuration = 60;

export async function GET() {
  try {
    return Response.json(await getTonight({ fresh: true }), { headers: { 'Cache-Control': 'public, max-age=0, s-maxage=60' } });
  } catch (error) {
    console.error('[tonight]', error);
    return Response.json({ error: 'The calls did not load. Please try again in a minute.' }, { status: 503, headers: { 'Cache-Control': 'no-store' } });
  }
}
