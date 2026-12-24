import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { pageMetadata } from '@/lib/site';

export const metadata: Metadata = pageMetadata({
  title: 'Ask about any share',
  description:
    'Ask about any NSE share, test a trading rule on years of real prices, scan the market, or have an idea explained in plain words.',
  path: '/ask-ai',
});

export default function AskAiLayout({ children }: { children: ReactNode }) {
  return children;
}
