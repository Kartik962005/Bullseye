'use client';

import { useEffect, useState } from 'react';

const EVENT = 'bullseye:say';

/** Shows a short message at the bottom of the screen, from anywhere. */
export const say = (text: string) => window.dispatchEvent(new CustomEvent(EVENT, { detail: text }));

export function Say() {
  const [text, setText] = useState('');
  const [on, setOn] = useState(false);
  useEffect(() => {
    let timer = 0;
    const show = (event: Event) => {
      const said = (event as CustomEvent<string>).detail;
      setText(said);
      setOn(true);
      window.clearTimeout(timer);
      // Long enough to read.
      timer = window.setTimeout(() => setOn(false), Math.max(3400, said.length * 70));
    };
    window.addEventListener(EVENT, show);
    return () => {
      window.removeEventListener(EVENT, show);
      window.clearTimeout(timer);
    };
  }, []);
  return (
    <div id="say" role="status" className={on ? 'on' : undefined}>
      {text}
    </div>
  );
}
