import type { Viewport } from 'next';
import { Suspense } from 'react';

import { Ask, AskFromUrl } from '@/components/ask/Ask';

/** The question field stays above the keyboard on phones. */
export const viewport: Viewport = { interactiveWidget: 'resizes-content' };

export default function Page() {
  return (
    <Suspense fallback={<Ask still />}>
      <AskFromUrl />
    </Suspense>
  );
}
