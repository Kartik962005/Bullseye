import { Home } from '@/components/tonight/Home';
import { DEFAULT_HUE, hueCss } from '@/lib/hues';
import { getMarket } from '@/lib/server/market';
import { getTonight } from '@/lib/server/tonight';

export const revalidate = 60;

/** Tonight's calls. The page is rebuilt behind the reader every minute, and the browser asks once more. */
export default async function Page() {
  const [first, shares] = await Promise.all([
    getTonight(),
    getMarket().then(
      market => market.shares.length,
      () => 0,
    ),
  ]);
  return (
    <>
      {/* The page's colour, there from the first paint. */}
      <style>{`:root{${hueCss(first.calls[0]?.hue ?? DEFAULT_HUE)}}`}</style>
      <Home first={first} shares={shares} />
    </>
  );
}
