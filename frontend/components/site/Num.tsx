'use client';

import { useLayoutEffect, useRef, useState } from 'react';

import { isStill } from '@/lib/ui';

// A number whose digits roll to their new value. Each digit keeps its natural
// width, so 181.60 is set as tightly as in a headline. Before the script runs
// the same characters stand in the same places.

type Cell = HTMLElement & { digit?: boolean; now?: number };
type Rolling = HTMLElement & { cells?: Cell[]; shown?: string };

const widths = new Map<string, number[]>();
const live = new Set<Rolling>();

function digitWidths(el: HTMLElement) {
  const style = getComputedStyle(el);
  const key = `${style.fontWeight} 100px ${style.fontFamily}`;
  let found = widths.get(key);
  if (!found) {
    const g = document.createElement('canvas').getContext('2d')!;
    g.font = key;
    found = Array.from({ length: 10 }, (_, d) => g.measureText(String(d)).width / 100);
    widths.set(key, found);
  }
  return found;
}

/** The web font may arrive after the first measurement. */
let watching = false;
function watchFonts() {
  if (watching) return;
  watching = true;
  void document.fonts.ready.then(() => {
    widths.clear();
    live.forEach(el => {
      const w = digitWidths(el);
      el.cells?.forEach(cell => {
        if (!cell.digit) return;
        cell.style.transitionDuration = '0s';
        cell.style.width = `${w[cell.now ?? 0]}em`;
      });
    });
  });
}

function roll(el: Rolling, text: string, quick: boolean) {
  if (el.shown === text) return;
  const still = isStill();
  const first = el.shown === undefined;
  if (first) {
    el.textContent = '';
    el.cells = [];
  }
  el.shown = text;
  const cells = el.cells!;
  const w = digitWidths(el);
  // Matched from the right, so units roll into units.
  [...text].reverse().forEach((character, k) => {
    const digit = character >= '0' && character <= '9';
    let cell = cells[k];
    if (!cell || cell.digit !== digit) {
      const next = document.createElement('span') as Cell;
      next.digit = digit;
      next.className = digit ? 'dg' : 'ch';
      if (digit) next.innerHTML = `<i>${Array.from({ length: 10 }, (_, d) => `<b>${d}</b>`).join('')}</i>`;
      if (!first && !still) next.classList.add('in');
      if (cell) cell.replaceWith(next);
      else el.prepend(next);
      cells[k] = cell = next;
    }
    if (digit) {
      const strip = cell.firstChild as HTMLElement;
      cell.now = Number(character);
      cell.style.width = `${w[cell.now]}em`;
      cell.style.transitionDuration = strip.style.transitionDuration = still || first ? '0s' : quick ? '.12s' : '';
      strip.style.transform = `translateY(${-cell.now}em)`;
    } else cell.textContent = character;
  });
  while (cells.length > text.length) cells.pop()!.remove();
}

const escape = (c: string) => (c === '&' ? '&amp;' : c === '<' ? '&lt;' : c);

/** `quick` follows a finger or a pointer closely instead of rolling at ease. */
export function Num({ value, quick = false, className = '' }: { value: string; quick?: boolean; className?: string }) {
  const ref = useRef<Rolling>(null);
  const [html] = useState(() => ({ __html: [...value].map(c => `<span class="ch">${escape(c)}</span>`).join('') }));
  useLayoutEffect(() => {
    const el = ref.current!;
    watchFonts();
    live.add(el);
    return () => {
      live.delete(el);
    };
  }, []);
  useLayoutEffect(() => roll(ref.current!, value, quick), [value, quick]);
  return (
    <>
      <span className="vh">{value}</span>
      <b ref={ref} aria-hidden className={`num ${className}`} dangerouslySetInnerHTML={html} />
    </>
  );
}
