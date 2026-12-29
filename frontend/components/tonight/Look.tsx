'use client';

import { useRouter } from 'next/navigation';
import { useDeferredValue, useMemo, useState } from 'react';

import { SearchIcon } from '@/components/site/Icons';
import { ShareLine } from '@/components/site/ShareRow';
import { Go } from '@/components/site/travel';
import { find, TRY } from '@/lib/find';
import { hueOf, NUMBER_NAMES, printNumber, sharePath } from '@/lib/market';
import { useMarket } from '@/lib/market-client';
import { inr } from '@/lib/ui';

const MOST = 6;

/** The search on the home page: names and plain rules, answered as you type. */
export function Look({ shares }: { shares: number }) {
  const [text, setText] = useState('');
  const [wanted, setWanted] = useState(false);
  const { market, failed, retry } = useMarket(wanted);
  const typed = useDeferredValue(text.trim());
  const found = useMemo(() => (market && typed ? find(market, typed) : null), [market, typed]);
  const router = useRouter();
  const all = `/screens?q=${encodeURIComponent(text.trim())}`;
  const ask = (query: string) => {
    setWanted(true);
    setText(query);
    if (failed) retry();
  };

  const abroad = found?.othersFirst ? MOST : Math.max(0, MOST - (found?.rows.length ?? 0));
  const others = (found?.others.slice(0, abroad) ?? []).map(other => (
    <Go key={other.ticker} className="hit" href={`/stock/${encodeURIComponent(other.ticker)}`}>
      <ShareLine name={other.name} sym={`${other.sym}, ${other.exchange}`} hue="slate" price={null} change={null} />
    </Go>
  ));
  const rows = found?.rows.slice(0, MOST - others.length) ?? [];
  const total = (found?.rows.length ?? 0) + (found?.others.length ?? 0);
  const rule = found?.kind === 'screen' && found.sort && found.sort !== 'chg' ? found.sort : null;

  return (
    <section className="wrap look">
      <h2>Look up any share</h2>
      <p className="sub">{shares ? `${inr(shares, 0)} shares. ` : ''}Type a name, or say what you want.</p>
      <form
        className="ask"
        role="search"
        onSubmit={event => {
          event.preventDefault();
          if (text.trim()) router.push(all);
        }}
      >
        <label className="vh" htmlFor="look">
          Search shares
        </label>
        <SearchIcon />
        <input
          id="look"
          type="text"
          autoComplete="off"
          spellCheck={false}
          enterKeyHint="search"
          placeholder="Banks below book value"
          value={text}
          onFocus={() => setWanted(true)}
          onChange={event => ask(event.target.value)}
        />
      </form>
      <div className="try">
        {TRY.slice(0, 4).map(example => (
          <button key={example} type="button" onClick={() => ask(example)}>
            {example}
          </button>
        ))}
      </div>
      <div className="hits" aria-live="polite">
        {typed && !market && <p className="ht">{failed ? 'The list of shares did not load. Type again to retry.' : 'Loading the shares…'}</p>}
        {found && total > 0 && (
          <>
            <p className="ht">{found.title}</p>
            {found.othersFirst && others}
            {rows.map(share => (
              <Go key={share.sym} className={`hit${rule ? ' ruled' : ''}`} href={sharePath(share.sym)}>
                <ShareLine
                  name={share.name}
                  sym={share.sym}
                  hue={hueOf(share)}
                  price={share.price}
                  change={share.chg}
                  extra={
                    rule && (
                      <span className="xn">
                        {printNumber(rule, share[rule])} <small>{NUMBER_NAMES[rule]}</small>
                      </span>
                    )
                  }
                />
              </Go>
            ))}
            {!found.othersFirst && others}
            {total > MOST && (
              <Go className="lk" href={all}>
                See all {inr(total, 0)}
              </Go>
            )}
          </>
        )}
        {typed && market && total === 0 && <p className="ht">Nothing matches that word for word. Press Enter and Bullseye reads the whole sentence.</p>}
      </div>
    </section>
  );
}
