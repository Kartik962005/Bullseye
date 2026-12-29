'use client';

import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';

/** Room at the right end of a table that is wider than its place, where it fades out. */
const FADE = 28;

/**
 * A small table. When it is wider than the screen its first column stays put and the
 * others stop beside it in whole columns, so no number is ever read with its first
 * digits covered.
 */
export function Grid({ name, head, wordy, children }: { name: string; head: ReactNode[]; /** Which columns hold sentences. */ wordy?: boolean[]; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);

  useLayoutEffect(() => {
    const el = box.current!;
    const fit = () => {
      el.style.removeProperty('--tail');
      const tooWide = el.scrollWidth > el.clientWidth + 1;
      if (tooWide) {
        el.style.setProperty('--tail', `${FADE}px`);
        const heads = [...el.querySelectorAll<HTMLElement>('thead th')];
        const own = heads[0].offsetWidth;
        const most = el.scrollWidth - el.clientWidth;
        // The last stop is where some column begins beside the first one, so the table gets that much longer.
        const stop = heads.slice(1).map(th => th.offsetLeft - own).find(left => left >= most) ?? most;
        el.style.setProperty('--own', `${own}px`);
        el.style.setProperty('--tail', `${FADE + stop - most}px`);
      }
      setWide(tooWide);
    };
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  return (
    <div
      ref={box}
      className={wide ? 'sideways wide' : 'sideways'}
      {...(wide && { tabIndex: 0, role: 'region', 'aria-label': `${name}, scrolls sideways` })}
      onScroll={event => event.currentTarget.classList.toggle('moved', event.currentTarget.scrollLeft > 2)}
    >
      <table className="tb2">
        <thead>
          <tr>
            {head.map((cell, i) => (
              <th key={i} scope="col" className={wordy?.[i] ? 'wordy' : undefined}>
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
