'use client';

import { useEffect, useRef, useState } from 'react';

import { EASE_OUT, isStill } from '@/lib/ui';

const escape = (text: string) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;');

/** One line of a headline. When its text changes, the new one rises into the old one's place. */
export function Swap({ text }: { text: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const shown = useRef(text);
  const [html] = useState(() => ({ __html: `<span>${escape(text)}</span>` }));
  useEffect(() => {
    if (shown.current === text) return;
    shown.current = text;
    const box = ref.current!;
    const old = box.lastElementChild as HTMLElement;
    [...box.children].slice(0, -1).forEach(child => child.remove());
    const next = old.cloneNode(false) as HTMLElement;
    next.textContent = text;
    box.append(next);
    if (isStill()) {
      old.remove();
      return;
    }
    old.setAttribute('aria-hidden', 'true');
    next.animate([{ transform: 'translateY(110%)' }, { transform: 'none' }], { duration: 760, easing: EASE_OUT });
    old.animate([{ transform: 'none' }, { transform: 'translateY(-112%)' }], { duration: 460, easing: 'cubic-bezier(.5,0,.2,1)', fill: 'forwards' }).onfinish = () => old.remove();
  }, [text]);
  return <span ref={ref} className="ln" dangerouslySetInnerHTML={html} />;
}
