'use client';

import { useEffect, useRef, type HTMLAttributes, type RefObject } from 'react';

import { isStill } from '@/lib/ui';

/**
 * Plays a block's entrance once, when it is scrolled to: the block holds the
 * class `wait` until then. A block already on screen, or a reader who asked for
 * less motion, simply gets it finished.
 */
export function useSeen(ref: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const el = ref.current;
    if (!el || isStill() || el.getBoundingClientRect().top < window.innerHeight * 0.9) return;
    el.classList.add('wait');
    const watcher = new IntersectionObserver(
      entries => {
        if (!entries.some(entry => entry.isIntersecting)) return;
        el.classList.remove('wait');
        watcher.disconnect();
      },
      { threshold: 0.25 },
    );
    watcher.observe(el);
    return () => {
      watcher.disconnect();
      el.classList.remove('wait');
    };
  }, [ref]);
}

export function Seen({ as: Tag = 'div', children, ...rest }: HTMLAttributes<HTMLElement> & { as?: 'div' | 'ul' | 'section' | 'ol' }) {
  const ref = useRef<HTMLElement>(null);
  useSeen(ref);
  return (
    <Tag ref={ref as never} {...rest}>
      {children}
    </Tag>
  );
}
