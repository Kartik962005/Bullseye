'use client';

import { usePathname } from 'next/navigation';
import { useEffect, useLayoutEffect, useRef } from 'react';

import { useAccount } from '@/components/account/Account';
import { loadMarket } from '@/lib/market-client';
import { currentTheme, setTheme, useTheme } from '@/lib/theme';
import { openFinder } from './Finder';
import { AskIcon, EmailIcon, Mark, RecordIcon, SearchIcon, StocksIcon, ThemeIcon, TonightIcon } from './Icons';
import { flood, Go, useArrival } from './travel';

const PAGES = [
  { href: '/', name: 'Tonight', Icon: TonightIcon },
  { href: '/screens', name: 'Stocks', Icon: StocksIcon },
  { href: '/record', name: 'Record', Icon: RecordIcon },
  { href: '/ask-ai', name: 'Ask', Icon: AskIcon },
];

const pageOf = (path: string) => (path === '/' ? '/' : (['/screens', '/record', '/ask-ai'].find(page => path.startsWith(page)) ?? (path.startsWith('/stock/') ? '/screens' : '')));
/** Pages that open on a field of colour; the header stands on it in white from the first paint. */
const onColour = (path: string) => path === '/' || path.startsWith('/stock/');

const HEAD_EVENT = 'bullseye:head';
/** Placed in a page whose coloured top arrives after the page itself. */
export function HeadSync() {
  useLayoutEffect(() => {
    window.dispatchEvent(new Event(HEAD_EVENT));
  });
  return null;
}

/**
 * White over a field of colour, dark over the page, and out of the way while
 * you read on. A block marks itself with data-top; data-top="pin" is one that
 * stays on screen while it is scrolled through.
 */
export function Header() {
  const pathname = usePathname();
  const page = pageOf(pathname);
  const { ready, user, settings, signIn, openEmails } = useAccount();
  const theme = useTheme();
  const top = useRef<HTMLElement>(null);
  const tabs = useRef<HTMLElement>(null);
  const dot = useRef<HTMLElement>(null);
  const last = useRef(0);
  const away = useRef(false);
  useArrival();

  useLayoutEffect(() => {
    const root = document.documentElement;
    const head = () => {
      const block = document.querySelector<HTMLElement>('[data-top]');
      const y = window.scrollY;
      const bottom = block ? block.getBoundingClientRect().bottom : 0;
      const over = Boolean(block) && bottom > 72;
      // It stands still only until its end comes into view; from then on it moves under the header.
      const pinned = over && block!.dataset.top === 'pin' && bottom >= window.innerHeight - 1;
      const moved = y - last.current;
      if (pinned || y < 24 || moved < -3) away.current = false;
      else if (moved > 3) away.current = true;
      last.current = y;
      const bar = top.current!.classList;
      bar.toggle('over', over);
      bar.toggle('solid', over && !pinned);
      bar.toggle('lift', !over && y > 8);
      bar.toggle('away', away.current);
      root.classList.toggle('deep', over);
      root.classList.toggle('gone', away.current);
      const low = tabs.current!;
      low.classList.toggle('over', over && bottom >= window.innerHeight - low.offsetHeight - 2);
    };
    const again = () => {
      last.current = window.scrollY;
      away.current = false;
      head();
    };
    again();
    window.addEventListener('scroll', head, { passive: true });
    window.addEventListener('resize', head);
    window.addEventListener(HEAD_EVENT, again);
    return () => {
      window.removeEventListener('scroll', head);
      window.removeEventListener('resize', head);
      window.removeEventListener(HEAD_EVENT, again);
    };
  }, [pathname]);

  // The dot under the page you are on slides to the next one.
  const placed = useRef(false);
  useLayoutEffect(() => {
    const place = () => {
      const link = top.current!.querySelector<HTMLElement>('nav [aria-current]');
      const mark = dot.current!;
      mark.style.opacity = link ? '1' : '0';
      if (link) mark.style.transform = `translateX(${link.offsetLeft + link.offsetWidth / 2}px)`;
    };
    if (!placed.current) {
      placed.current = true;
      dot.current!.style.transition = 'none';
      requestAnimationFrame(() => dot.current && (dot.current.style.transition = ''));
    }
    place();
    void document.fonts.ready.then(place);
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [page]);

  // "/" or Ctrl K opens the search from anywhere.
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      const typing = (event.target as HTMLElement).closest?.('input, textarea, select, [contenteditable]');
      if ((event.key === '/' && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) || (event.key.toLowerCase() === 'k' && (event.ctrlKey || event.metaKey))) {
        event.preventDefault();
        openFinder(true);
      }
    };
    window.addEventListener('keydown', press);
    return () => window.removeEventListener('keydown', press);
  }, []);

  const over = onColour(pathname) ? ' over' : '';
  const emails = Boolean(settings?.daily_stock_email_enabled);
  return (
    <>
      <header id="top" ref={top} className={`top${over}`}>
        <Go href="/" className="logo">
          <Mark />
          Bullseye
        </Go>
        <nav aria-label="Main">
          {PAGES.map(({ href, name }) => (
            <Go key={href} href={href} aria-current={page === href ? 'page' : undefined}>
              {name}
            </Go>
          ))}
          <i ref={dot} className="nd" aria-hidden="true" />
        </nav>
        <div className="tools">
          <button
            type="button"
            className="opener"
            aria-label="Search shares"
            aria-keyshortcuts="/"
            onPointerEnter={() => void loadMarket().catch(() => {})}
            onClick={event => openFinder(event.detail === 0)}
          >
            <SearchIcon />
            <span>Search</span>
            <kbd>/</kbd>
          </button>
          <button
            type="button"
            className="themer"
            aria-label={theme === 'dark' ? 'Use the light theme' : 'Use the dark theme'}
            onClick={event => {
              const box = event.currentTarget.getBoundingClientRect();
              flood(box.left + box.width / 2, box.top + box.height / 2, () => setTheme(currentTheme() === 'dark' ? 'light' : 'dark'));
            }}
          >
            <ThemeIcon />
          </button>
          <button type="button" className="sign" data-ready={ready || undefined} onClick={() => (user ? openEmails() : signIn())}>
            {user ? 'Account' : 'Sign in'}
            {user && emails && <span className="vh">, evening email on</span>}
          </button>
        </div>
      </header>
      <nav ref={tabs} className={`tabs${over}`} aria-label="Main">
        {PAGES.map(({ href, name, Icon }) => (
          <Go key={href} href={href} aria-current={page === href ? 'page' : undefined}>
            <Icon />
            {name}
          </Go>
        ))}
        <button type="button" onClick={() => openEmails()}>
          <EmailIcon />
          {user ? 'Account' : 'Email'}
        </button>
      </nav>
    </>
  );
}
