import type { Metadata, Viewport } from 'next';
import { Red_Hat_Display, Red_Hat_Text } from 'next/font/google';
import { Analytics } from '@vercel/analytics/next';

import { AccountProvider } from '@/components/account/Account';
import { Finder } from '@/components/site/Finder';
import { Header } from '@/components/site/Header';
import { Say } from '@/components/site/Say';
import { Warmup } from '@/components/site/Warmup';
import { SITE_DESCRIPTION, SITE_NAME, SITE_URL } from '@/lib/site';
import { DEFAULT_THEME, THEME_BAR_COLOR, THEME_BOOT_SCRIPT } from '@/lib/theme-boot';
import './globals.css';

// One family in two cuts: the wide one for headlines and prices, the plain one
// for reading. next/font serves both from this site.
const display = Red_Hat_Display({ variable: '--font-disp', subsets: ['latin'], display: 'swap' });
const text = Red_Hat_Text({ variable: '--font-text', subsets: ['latin'], display: 'swap' });

const TITLE = 'Bullseye: research for Indian stocks';

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: TITLE, template: '%s | Bullseye' },
  description: SITE_DESCRIPTION,
  applicationName: SITE_NAME,
  alternates: { canonical: '/' },
  openGraph: { type: 'website', siteName: SITE_NAME, locale: 'en_IN', url: '/', title: TITLE, description: SITE_DESCRIPTION },
  twitter: { card: 'summary_large_image', title: TITLE, description: SITE_DESCRIPTION },
  robots: { index: true, follow: true },
};

export const viewport: Viewport = {
  // Light by default; the boot script and the theme switch update it for dark.
  themeColor: THEME_BAR_COLOR.light,
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${display.variable} ${text.variable}`} data-theme={DEFAULT_THEME} suppressHydrationWarning>
      <head>
        {/* Sets the saved or system theme before the first paint, so it never flashes. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
      </head>
      <body>
        <a href="#main" className="skip">
          Skip to the page
        </a>
        <AccountProvider>
          <Header />
          {children}
          <Finder />
        </AccountProvider>
        <Say />
        <Warmup />
        <Analytics />
      </body>
    </html>
  );
}
