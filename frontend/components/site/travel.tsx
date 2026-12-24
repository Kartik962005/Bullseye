'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useCallback, useLayoutEffect, type ComponentProps, type MouseEvent } from 'react';

import { isStill } from '@/lib/ui';

// Moving between pages. A share opens as a circle of its colour from where you
// pressed; other pages cross-fade. The keyboard, a request for less motion and
// older browsers get a plain page change.

/** Lets the running change finish; set while the next page is on its way. */
let arrived: (() => void) | null = null;

/** Plays `change` behind a growing circle at x, y (or a fade). */
export function flood(x: number, y: number, change: () => void | Promise<void>, how: 'flood' | 'fade' = 'flood') {
  if (isStill() || typeof document.startViewTransition !== 'function' || document.hidden) {
    void change();
    return;
  }
  const root = document.documentElement;
  const reach = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
  root.style.setProperty('--vx', `${x}px`);
  root.style.setProperty('--vy', `${y}px`);
  root.style.setProperty('--vr', `${reach}px`);
  root.dataset.vt = how;
  const transition = document.startViewTransition(change);
  // A second change cuts the first one short; that is not an error.
  transition.ready.catch(() => {});
  transition.finished.catch(() => {}).finally(() => {
    delete root.dataset.vt;
  });
}

type Press = { clientX: number; clientY: number; detail: number };

/** Goes to a page of this site, with the movement that suits where it was pressed. */
export function useTravel() {
  const router = useRouter();
  return useCallback(
    (href: string, press?: Press) => {
      const target = new URL(href, window.location.href);
      if (target.pathname === window.location.pathname && target.search === window.location.search && !target.hash) {
        window.scrollTo({ top: 0, behavior: isStill() ? 'instant' : 'smooth' });
        return;
      }
      if (!press || press.detail === 0) {
        router.push(href);
        return;
      }
      flood(
        press.clientX,
        press.clientY,
        () =>
          new Promise<void>(done => {
            arrived = done;
            router.push(href);
            // A slow page must not hold the screen still.
            window.setTimeout(done, 700);
          }),
        target.pathname.startsWith('/stock/') ? 'flood' : 'fade',
      );
    },
    [router],
  );
}

/** Used once, by the header: tells a running change that the next page is on screen. */
export function useArrival() {
  const pathname = usePathname();
  useLayoutEffect(() => {
    arrived?.();
    arrived = null;
  }, [pathname]);
}

/** A link to a page of this site that travels. */
export function Go({ href, onClick, children, ...rest }: Omit<ComponentProps<typeof Link>, 'href'> & { href: string }) {
  const travel = useTravel();
  return (
    <Link
      href={href}
      {...rest}
      onClick={(event: MouseEvent<HTMLAnchorElement>) => {
        onClick?.(event);
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        travel(href, event);
      }}
    >
      {children}
    </Link>
  );
}
