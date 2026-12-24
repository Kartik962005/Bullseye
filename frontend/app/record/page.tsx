import { Record } from '@/components/record/Record';
import { DEFAULT_HUE, hueCss } from '@/lib/hues';
import { getTonight } from '@/lib/server/tonight';
import { pageMetadata } from '@/lib/site';

export const revalidate = 60;

export const metadata = pageMetadata({
  title: 'The record',
  description: 'Every Bullseye call of the last sessions and how it ended after costs, with the totals since the start. Losing days are shown too.',
  path: '/record',
});

export default async function Page() {
  const first = await getTonight();
  return (
    <>
      <style>{`:root{${hueCss(first.calls[0]?.hue ?? DEFAULT_HUE)}}`}</style>
      <Record first={first} />
    </>
  );
}
