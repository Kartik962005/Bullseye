'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';

import { hueOf, sharePath, type Market, type Share } from '@/lib/market';
import { useMarket } from '@/lib/market-client';
import { find } from '@/lib/find';
import type { HueName } from '@/lib/hues';
import { listName, type Tonight } from '@/lib/tonight';
import { useClock, useTonight } from '@/lib/tonight-client';
import { inr } from '@/lib/ui';
import { CloseIcon, SearchIcon } from './Icons';
import { ShareLine } from './ShareRow';
import { useTravel } from './travel';

const EVENT = 'bullseye:find';
/** Opens the search window. `quiet` leaves out its entrance, for the keyboard. */
export const openFinder = (quiet = false) => window.dispatchEvent(new CustomEvent(EVENT, { detail: quiet }));

const MOST = 7;
type Row = { key: string; href: string; name: string; sym: string; hue: HueName; price: number | null; change: number | null };

const rowOf = (share: Share): Row => ({ key: share.sym, href: sharePath(share.sym), name: share.name, sym: share.sym, hue: hueOf(share), price: share.price, change: share.chg });

function rowsFor(query: string, market: Market | undefined, failed: boolean, tonight: Tonight | undefined, today: string): { title: string; rows: Row[]; all?: number } {
  if (!query) {
    const calls = tonight?.calls ?? [];
    if (!calls.length || !tonight?.target) return { title: 'Type a name, a sector, or a rule such as “P/E under 12”.', rows: [] };
    return {
      title: listName(tonight.target, today, calls.length),
      rows: calls.map(call => ({
        key: call.symbol,
        href: sharePath(call.symbol),
        name: call.name,
        sym: call.symbol,
        hue: call.hue,
        price: call.close,
        change: (call.close / (call.closes.at(-2) ?? call.close) - 1) * 100,
      })),
    };
  }
  if (!market) return { title: failed ? 'The list of shares did not load. Type again to retry.' : 'Loading the shares…', rows: [] };
  const found = find(market, query);
  const here = (found?.rows ?? []).slice(0, MOST).map(rowOf);
  const others = (found?.others ?? [])
    .slice(0, MOST)
    .map((o): Row => ({ key: o.ticker, href: `/stock/${encodeURIComponent(o.ticker)}`, name: o.name, sym: `${o.sym}, ${o.exchange}`, hue: 'slate', price: null, change: null }));
  const rows = (found?.othersFirst ? [...others, ...here] : [...here, ...others]).slice(0, MOST);
  if (!rows.length) return { title: 'Nothing matches that. Try a name, a sector, or a rule such as “P/E under 12”.', rows };
  return { title: found!.title, rows, all: found!.rows.length > MOST ? found!.rows.length : undefined };
}

/** Quick search over every share, from anywhere with the / key. */
export function Finder() {
  const dialog = useRef<HTMLDialogElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [wanted, setWanted] = useState(false);
  const [query, setQuery] = useState('');
  const [on, setOn] = useState(0);
  const { market, failed, retry } = useMarket(wanted);
  const { tonight } = useTonight(undefined, wanted);
  const clock = useClock();
  const router = useRouter();
  const travel = useTravel();

  useEffect(() => {
    const open = (event: Event) => {
      const window_ = dialog.current!;
      if (window_.open) return;
      window_.classList.toggle('quiet', Boolean((event as CustomEvent<boolean>).detail));
      setWanted(true);
      setQuery('');
      setOn(0);
      window_.showModal();
      field.current!.focus();
    };
    window.addEventListener(EVENT, open);
    return () => window.removeEventListener(EVENT, open);
  }, []);

  const typed = query.trim();
  const { title, rows, all } = rowsFor(typed, market, failed, tonight, clock?.today ?? '');
  const at = Math.min(on, rows.length - 1);
  const close = () => dialog.current?.close();
  const move = (step: number) => {
    if (!rows.length) return;
    const next = (at + step + rows.length) % rows.length;
    setOn(next);
    list.current?.children[next]?.scrollIntoView({ block: 'nearest' });
  };

  return (
    <dialog
      id="find"
      ref={dialog}
      aria-label="Search shares"
      onClick={event => {
        if (event.target === dialog.current) close();
      }}
    >
      <div className="fb">
        <SearchIcon />
        <label className="vh" htmlFor="fq">
          Search shares
        </label>
        <input
          id="fq"
          ref={field}
          type="text"
          role="combobox"
          aria-expanded={rows.length > 0}
          aria-controls="fl"
          aria-autocomplete="list"
          aria-activedescendant={rows.length ? `fo${at}` : undefined}
          autoComplete="off"
          spellCheck={false}
          enterKeyHint="go"
          placeholder="A name, or say what you want"
          value={query}
          onChange={event => {
            setQuery(event.target.value);
            setOn(0);
            if (failed) retry();
          }}
          onKeyDown={event => {
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
              event.preventDefault();
              move(event.key === 'ArrowDown' ? 1 : -1);
            } else if (event.key === 'Enter' && rows[at]) {
              event.preventDefault();
              close();
              router.push(rows[at].href);
            }
          }}
        />
        <button type="button" className="fx" aria-label="Close search" onClick={close}>
          <CloseIcon />
        </button>
      </div>
      <p id="fn" role="status">
        {title}
      </p>
      <div id="fl" ref={list} role="listbox" aria-label="Shares">
        {rows.map((row, i) => (
          <a
            key={row.key}
            id={`fo${i}`}
            className="hit"
            role="option"
            tabIndex={-1}
            aria-selected={i === at}
            href={row.href}
            onPointerMove={() => i !== at && setOn(i)}
            onClick={event => {
              if (event.metaKey || event.ctrlKey || event.shiftKey) return;
              event.preventDefault();
              close();
              travel(row.href, event);
            }}
          >
            <ShareLine name={row.name} sym={row.sym} hue={row.hue} price={row.price} change={row.change} />
          </a>
        ))}
      </div>
      {all !== undefined && (
        <a
          className="lk all"
          href={`/screens?q=${encodeURIComponent(typed)}`}
          onClick={event => {
            if (event.metaKey || event.ctrlKey || event.shiftKey) return;
            event.preventDefault();
            close();
            router.push(`/screens?q=${encodeURIComponent(typed)}`);
          }}
        >
          See all {inr(all, 0)}
        </a>
      )}
    </dialog>
  );
}
