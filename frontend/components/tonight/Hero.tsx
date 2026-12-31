'use client';

import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';

import { SEBI } from '@/components/site/Closing';
import { Num } from '@/components/site/Num';
import { Stepper, useAmount } from '@/components/site/Stepper';
import { Swap } from '@/components/site/Swap';
import { hueCss, unpaintPage } from '@/lib/hues';
import { createSignal, useSignal, type Signal } from '@/lib/signal';
import { goalName, inHalves, isSell, listName, planText, story, tradeOf, verb, type Call, type Tonight } from '@/lib/tonight';
import { glide, inr, rupees, weekday, whenIs } from '@/lib/ui';
import { createHero, goalOf, moveText, type HeroChart } from './hero-chart';

type Priced = { price: number; quick: boolean };
type Read = { close: number; label: string };

/**
 * The first screen: one chart that starts as six months of a share and ends, as
 * you scroll, as one trade whose result you can drag. Mounted once per list.
 */
export function Hero({ tonight, today, target }: { tonight: Tonight; today: string; target: string }) {
  const { typical } = tonight;
  // Every refresh brings the same calls as a new list; the chart keeps the first.
  const [calls] = useState(tonight.calls);
  const [k, setK] = useState(0);
  const call = calls[k];
  const when = whenIs(target, today);
  const [priced] = useState(() => createSignal<Priced>({ price: calls[0].close, quick: false }));
  const [reading] = useState(() => createSignal<Read>({ close: calls[0].close, label: `${weekday(calls[0].dates.at(-1)!)}’s close` }));
  const [colour] = useState(() => ({ __html: `<div class="f" style="${hueCss(calls[0].hue)}"></div>` }));
  const chart = useRef<HeroChart | null>(null);
  const hero = useRef<HTMLElement>(null);

  // Given back before whatever comes next is painted, so that it does not lose its own colour.
  useLayoutEffect(() => unpaintPage, []);
  useEffect(() => {
    const root = hero.current!;
    const one = <T extends Element = HTMLElement>(selector: string) => root.querySelector<T>(selector)!;
    const made = createHero(
      {
        hero: root,
        pin: one('.pin'),
        canvas: one<HTMLCanvasElement>('canvas'),
        fields: one('.fields'),
        msgs: [...root.querySelectorAll<HTMLElement>('.msg')],
        grip: one('.grip'),
        bar: one('.bar'),
        who: one('.who'),
        reading: one('.rdg'),
        move: one('.gp'),
        day: one('.zn'),
        levels: [...root.querySelectorAll<HTMLElement>('.lv')],
      },
      calls,
      { picked: setK, priced: (price, quick) => priced.set({ price, quick }), read: (close, label) => reading.set({ close, label }) },
      0,
    );
    chart.current = made;
    return () => {
      made.end();
      chart.current = null;
    };
  }, [calls, priced, reading]);

  const ahead = `${when[0].toUpperCase()}${when.slice(1)}`.replace(/^On /, '');
  useEffect(() => chart.current?.ahead(ahead), [ahead]);
  // The words above the chart decide where it may start.
  useEffect(() => chart.current?.refit(), [k, when]);

  const why = story(call, today, target);
  const sell = isSell(call);
  return (
    <section className="hero" id="hero" data-top="pin" ref={hero}>
      <div className="pin">
        <div className="fields" dangerouslySetInnerHTML={colour} />
        <canvas aria-hidden="true" />

        <div className="msg on">
          <h1>
            <Swap text={call.name} /> <Swap text={`is likely to ${verb(call)}`} /> <Swap text={`the market ${when}`} />
          </h1>
          <div className="side">
            <p>
              Every evening Bullseye reads 200 large Indian shares and picks up to three that are most likely to fall behind the next day.
            </p>
            <div className="acts">
              <a className="btn" href="#email" onClick={event => (event.preventDefault(), glide(document.getElementById('email')!.getBoundingClientRect().top + window.scrollY, 1100))}>
                Get them by email
              </a>
              <button
                type="button"
                className="lk"
                onClick={event => {
                  const to = chart.current?.why() ?? 0;
                  if (event.detail === 0) window.scrollTo({ top: to, behavior: 'instant' });
                  else glide(to);
                }}
              >
                See why
              </button>
            </div>
          </div>
        </div>

        <div className="msg">
          <h2 key={`a${k}`} className="fresh">
            {why.head[0]}
            <br />
            {why.head[1]}
          </h2>
          <div className="side">
            <p key={`b${k}`} className="fresh">
              <span className="more">{why.rest} </span>
              {why.model}
              {typical ? ` A typical share ${sell ? 'trails' : 'beats'} it on ${sell ? typical : 100 - typical}% of days.` : ''}
              {call.bigNews ? ' It is in the news today, which the model does not read.' : ''}
            </p>
          </div>
        </div>

        <div className="msg">
          <h2>The plan for {weekday(target)}</h2>
          <div className="side">
            <p key={`c${k}`} className="fresh">
              {planText(call)}
            </p>
          </div>
        </div>

        <Money call={call} priced={priced} hero={hero} />

        <Reading signal={reading} />
        <div className="lab gp">{moveText(call)}</div>
        <div className="lab lv">
          Stop <b>{inr(call.stop)}</b>
        </div>
        <div className="lab lv">
          {call.sellAt && (
            <>
              Sell at <b>{inr(call.sellAt)}</b>
              <span className="wide"> or better</span>
            </>
          )}
        </div>
        <div className="lab lv">
          {inHalves(call) ? (
            <>
              Target<span className="wide"> (half)</span>
            </>
          ) : (
            goalName(call)
          )}{' '}
          <b>{inr(goalOf(call))}</b>
        </div>
        <div className="lab lv">
          {sell ? 'Sold' : 'Bought'} at <b>{inr(call.close)}</b>
        </div>
        <div className="lab zn">
          {weekday(target)} {longDayOf(target)}
        </div>
        <div className="grip" role="slider" tabIndex={-1} aria-valuenow={calls[0].close} aria-orientation="vertical" aria-label={sell ? 'Price you buy back at' : 'Price you sell at'} />

        <div className="bar">
          <div
            className="who names"
            role="radiogroup"
            aria-label={listName(target, today, calls.length)}
            hidden={calls.length < 2}
            style={{ '--letters': calls.reduce((sum, c) => sum + c.name.length, 0) } as CSSProperties}
          >
            {calls.map((c, i) => (
              <button key={c.symbol} type="button" role="radio" aria-checked={i === 0} data-k={i}>
                {c.name}
                <i />
              </button>
            ))}
          </div>
          <p className="sebi">{SEBI}</p>
        </div>
      </div>
    </section>
  );
}

const longDayOf = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', timeZone: 'UTC' });

/** The close of the day being read, beside the dot. The chart itself is not for screen readers; its story is told in words. */
function Reading({ signal }: { signal: Signal<Read> }) {
  const { close, label } = useSignal(signal);
  return (
    <div className="lab rdg" aria-hidden="true">
      <Num value={inr(close)} quick />
      <span>{label}</span>
    </div>
  );
}

/** The last screen: what the trade could make or lose, at the price the dot stands at. "Could", since nobody knows
 *  where the day will end: said as a fact, the result at the target was read as a forecast. */
function Money({ call, priced, hero }: { call: Call; priced: Signal<Priced>; hero: React.RefObject<HTMLElement | null> }) {
  const { price, quick } = useSignal(priced);
  const amount = useAmount();
  const trade = tradeOf(call, amount);
  const made = trade.at(price);
  const sell = isSell(call);
  const goal = goalOf(call);
  const near = (level: number) => Math.abs(price - level) < 1e-6;
  const act = sell ? 'the shares back' : 'the shares';
  const how =
    call.target && near(goal) ? `The target ${sell ? 'buys' : 'sells'} ${act}` : near(call.stop) ? `The stop ${sell ? 'buys' : 'sells'} ${act}` : `You ${sell ? 'buy' : 'sell'} ${act}`;
  const worth = `worth ${rupees(trade.value)}, after costs`;

  const spoken = `${inr(price)}, you could ${made >= 0 ? 'make' : 'lose'} ${rupees(Math.abs(made))}`;
  useEffect(() => {
    hero.current?.querySelector('.grip')?.setAttribute('aria-valuetext', spoken);
  }, [hero, spoken]);

  return (
    <div className="msg">
      <h2 className="pl">
        <Swap text={!trade.shares ? 'One share risks' : made >= 0 ? 'You could make' : 'You could lose'} />
        <Num value={rupees(trade.shares ? Math.abs(made) : trade.perShare)} quick={quick} />
      </h2>
      <div className="side">
        <p className="pt2">
          {trade.shares
            ? inHalves(call) && near(goal) && trade.shares > 1
              ? `Half the shares go at the target, ${inr(price)}. This is for all ${inr(trade.shares, 0)}, ${worth}.`
              : `${how} at ${inr(price)}. That is on ${inr(trade.shares, 0)} ${trade.shares === 1 ? 'share' : 'shares'} ${worth}.`
            : `That is more than the ${rupees(amount)} you chose, so there is no trade at this size. Choose a larger amount to see one.`}
        </p>
        <Stepper />
      </div>
    </div>
  );
}
