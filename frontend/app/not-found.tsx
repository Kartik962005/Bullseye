import { Alone } from '@/components/site/Alone';
import { Go } from '@/components/site/travel';

export const metadata = { title: 'Page not found', robots: { index: false } };

export default function NotFound() {
  return (
    <Alone
      title="There is no page here"
      actions={
        <>
          <Go className="btn" href="/">
            See tonight’s calls
          </Go>
          <Go className="lk" href="/screens">
            Find a share
          </Go>
        </>
      }
    >
      The link may be old, or the address has a typing mistake.
    </Alone>
  );
}
