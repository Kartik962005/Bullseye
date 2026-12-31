'use client';

import { useEffect, useRef, useState, type PointerEvent } from 'react';
import useSWR from 'swr';

import { Num } from '@/components/site/Num';
import { Stepper, useAmount } from '@/components/site/Stepper';
import { goalOf } from '@/components/tonight/hero-chart';
import { liveText } from '@/components/tonight/Trio';
import { loadSessionLevels, type PlanStats } from '@/lib/daily-picks';
import { liveState } from '@/lib/live';
import { closeOf, factSentence, goalName, inHalves, isSell, tradeOf, type Call, type Tonight } from '@/lib/tonight';
import { useClock } from '@/lib/tonight-client';
import { clamp, dayMonth, inr, longDay, rupees, weekday, whenIs } from '@/lib/ui';

const percent = (fraction: number) => `${(fraction * 100).toFixed(1)}%`;

/** The plan for one of tonight's calls: the orders, what they can make or lose, and how to place them. */
export function SharePlan({ call, tonight, target }: { call: Call; tonight: Tonight; target: string }) {
  const clock = useClock();
  const today = clock?.today ?? tonight.today;
  const sell = isSell(call);
  const goal = goalOf(call);
  const trading = clock?.phase === 'open' && today === target;
  const { data: levels } = useSWR(trading ? `levels:${call.symbol}` : null, () => loadSessionLevels([call.symbol]), { refreshInterval: 60_000 });
  const live = levels ? liveState(levels.levels[call.symbol], call) : null;
  // Until the share has opened, the stop and the target are those for an opening at the last close.
  const opened = live && live.kind !== 'skipped' ? live : null;
  const [stopAt, goalAt] = [opened?.stop ?? call.stop, opened?.target ?? goal];
  const typical = tonight.typical;

  return (
    <section className="wrap tomorrow">
      <div className="two">
        <h2>The plan for {weekday(target)}</h2>
        <div>
          <p>
            {call.facts.slice(0, 2).map(factSentence).join(' ')} Our model gives it a {Math.round(call.chance)}% chance of {sell ? 'trailing' : 'beating'} the market {whenIs(target, today)}.
            {typical ? ` A typical share ${sell ? 'trails' : 'beats'} it on ${sell ? typical : 100 - typical}% of days.` : ''}
          </p>
        </div>
      </div>
      {live && <p className="nowline">{liveText(live, call)}</p>}
      <dl className="nums">
        <div>
          <dt>{sell ? 'Sell at, or better' : 'Buy at'}</dt>
          <dd>{call.sellAt ? inr(call.sellAt) : 'The open'}</dd>
        </div>
        <div>
          <dt>Stop</dt>
          <dd>{inr(stopAt)}</dd>
        </div>
        <div>
          <dt>{goalName(call)}</dt>
          <dd>{inr(goalAt)}</dd>
        </div>
        <div>
          <dt>Place the order</dt>
          <dd>9:00 to 9:08</dd>
        </div>
      </dl>
      {sell && call.target && call.targetPct && (
        <p className="sized">
          {opened
            ? `The stop and the target are for today’s opening price of ${inr(opened.open)}.`
            : `The stop and the target are for an opening at ${closeOf(tonight.dataDate)} of ${inr(call.close)}. If your sell fills at another price, set the stop ${percent(call.stopPct)} above it and the target ${percent(call.targetPct)} below it.`}
          {call.usualDay && call.usualClose
            ? ` On a usual day this share moves about ${percent(call.usualDay)} between its lowest and highest price, and a call like this typically closes about ${percent(call.usualClose)} below its open. So the target is a price to take some profit at, not a forecast.`
            : ''}
        </p>
      )}
      <Slider call={call} day={tonight.dataDate} />
      <How call={call} tested={tonight.tested} stop={stopAt} goal={goalAt} />
      {call.news.length > 0 && (
        <div className="newsl">
          <h3>In the news</h3>
          <ul>
            {call.news.map(item => (
              <li key={item.title}>
                {item.url ? (
                  <a href={item.url} target="_blank" rel="noreferrer nofollow">
                    {item.title}
                  </a>
                ) : (
                  item.title
                )}
                <small>{[item.source, item.published ? dayMonth(item.published) : ''].filter(Boolean).join(', ')}</small>
              </li>
            ))}
          </ul>
          <p>{call.bigNews ? 'There is big news on this company. ' : ''}The model does not read the news.</p>
        </div>
      )}
    </section>
  );
}

/** Drag the price between the target and the stop to see what the trade makes or loses. */
function Slider({ call, day }: { call: Call; day: string | null }) {
  const sell = isSell(call);
  const goal = goalOf(call);
  const amount = useAmount();
  const trade = tradeOf(call, amount);
  const [price, setPrice] = useState(goal);
  const [quick, setQuick] = useState(false);
  const rule = useRef<HTMLDivElement>(null);
  const knob = useRef<HTMLDivElement>(null);
  const fill = useRef<HTMLDivElement>(null);
  const drag = useRef<number | null>(null);
  const place = (v: number) => (v - goal) / (call.stop - goal);
  const made = trade.at(price);
  const wins = trade.shares ? made >= 0 : sell ? price < call.close : price > call.close;
  const halves = inHalves(call) && trade.shares > 1 && Math.abs(price - goal) < 1e-6;

  useEffect(() => {
    const draw = () => {
      const width = rule.current!.clientWidth;
      const [a, b] = [place(call.close), place(price)];
      knob.current!.style.transform = `translateX(${b * width}px)`;
      fill.current!.style.transform = `translateX(${Math.min(a, b) * width}px) scaleX(${Math.abs(a - b)})`;
      fill.current!.classList.toggle('no', b > a);
    };
    draw();
    const watch = new ResizeObserver(draw);
    watch.observe(rule.current!);
    return () => watch.disconnect();
  });

  const at = (v: number) => {
    setQuick(true);
    setPrice(clamp(v, Math.min(goal, call.stop), Math.max(goal, call.stop)));
  };
  const move = (event: PointerEvent) => {
    if (drag.current === null) return;
    const box = rule.current!.getBoundingClientRect();
    at(goal + clamp((event.clientX - drag.current - box.left) / box.width) * (call.stop - goal));
  };
  const drop = () => (drag.current = null);
  // The price to sell at and the close often stand side by side: then one label ends at its mark and the other begins there.
  const limit = call.sellAt ? place(call.sellAt) : null;
  const beside = limit !== null && place(call.close) - limit < 0.25;
  const marks: Array<[string, number, string]> = [
    [call.target ? 'Target' : sell ? 'Likely low' : 'Likely high', goal, ' first'],
    ...(call.sellAt ? ([['Sell at', call.sellAt, limit! < 0.25 ? ' mid' : ' mid ends']] as Array<[string, number, string]>) : []),
    [day ? closeOf(day) : 'Last close', call.close, beside && limit! >= 0.25 ? ' begins' : ''],
    ['Stop', call.stop, ' last'],
  ];

  return (
    <div className="calc">
      <div className="ct">
        <div>
          <p className="cs">
            {sell ? 'Buy back' : 'Sell'} at <Num value={inr(price)} quick={quick} /> and you {wins ? 'make' : 'lose'} <Num value={rupees(Math.abs(made))} quick={quick} />
          </p>
          <p>
            {trade.shares
              ? `That is on ${inr(trade.shares, 0)} ${trade.shares === 1 ? 'share' : 'shares'} worth ${rupees(trade.value)}, ${sell ? 'sold' : 'bought'} at ${closeOf(day)}, with costs taken off.${halves ? ' Half of them go at the target. The rest go by 3:15, at whatever the price is then.' : ''}`
              : `One share can lose ${rupees(trade.perShare)}. That is more than the ${rupees(amount)} you chose, so there is no trade at this size.`}
          </p>
        </div>
        <Stepper />
      </div>
      <div className="rule" ref={rule}>
        <div className="fil" ref={fill} />
        {marks.map(([name, value, kind]) => (
          <div key={name} className={`tk${kind}`} style={{ left: `${(place(value) * 100).toFixed(2)}%` }}>
            <span>
              <b>{inr(value)}</b>
              <small>{name}</small>
            </span>
          </div>
        ))}
        <div
          className="knob"
          ref={knob}
          role="slider"
          tabIndex={0}
          aria-label={sell ? 'Price you buy back at' : 'Price you sell at'}
          aria-valuemin={Math.min(goal, call.stop)}
          aria-valuemax={Math.max(goal, call.stop)}
          aria-valuenow={Number(price.toFixed(2))}
          aria-valuetext={`${inr(price)}, you ${wins ? 'make' : 'lose'} ${rupees(Math.abs(made))}`}
          onPointerDown={event => {
            event.currentTarget.setPointerCapture(event.pointerId);
            const box = event.currentTarget.getBoundingClientRect();
            drag.current = event.clientX - (box.left + box.width / 2);
          }}
          onPointerMove={move}
          onPointerUp={drop}
          onPointerCancel={drop}
          onLostPointerCapture={drop}
          onKeyDown={event => {
            const step = (call.stop - goal) / 40;
            const by = { ArrowRight: step, ArrowUp: step, ArrowLeft: -step, ArrowDown: -step, PageUp: step * 5, PageDown: -step * 5 }[event.key];
            const to = event.key === 'Home' ? goal : event.key === 'End' ? call.stop : by ? price + by : null;
            if (to === null) return;
            event.preventDefault();
            at(to);
          }}
        />
      </div>
    </div>
  );
}

function How({ call, tested, stop, goal }: { call: Call; tested: PlanStats | null; stop: number; goal: number }) {
  const steps = isSell(call)
    ? [
        call.sellAt
          ? `Between 9:00 and 9:08 AM, place a limit order to sell at ${inr(call.sellAt)}. Mark it intraday (MIS). It fills at the official opening price, if that is ${inr(call.sellAt)} or higher.`
          : 'Between 9:00 and 9:08 AM, place an order to sell at the open. Mark it intraday (MIS).',
        'If it has not filled by 9:15, cancel it and skip this share for the day. Shares that opened lower than this lost money in our tests.',
        inHalves(call)
          ? `If it filled, add a stop order (SL-M) to buy all of it back at ${inr(stop)}, and a limit order to buy half back at ${inr(goal)}. When the target fills, cut the stop to the half that is left.`
          : `If it filled, add a stop order (SL-M) to buy back at ${inr(stop)}${call.target ? ` and a limit order to buy back at ${inr(goal)}. When one of them fills, cancel the other` : ''}.`,
        'Buy back whatever is still open by 3:15 PM.',
      ]
    : [
        'Between 9:00 and 9:08 AM, place an order to buy at the open.',
        `Once it has filled, add a stop order (SL-M) to sell at ${inr(stop)}. This side has no tested target yet.`,
        'Sell whatever is still open by 3:15 PM.',
      ];
  return (
    <div className="how">
      <h3>How to place it</h3>
      <ol>
        {steps.map(step => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <p>
        Prices here come from Yahoo Finance, so check your broker’s screen first. All of an evening’s calls are the same kind of trade, and one strong market day can stop out every one of them.
        {tested
          ? ` We tested this plan on ${inr(tested.calls, 0)} trades the model had never seen${tested.first_day && tested.last_day ? `, from ${longDay(tested.first_day)} ${tested.first_day.slice(0, 4)} to ${longDay(tested.last_day)} ${tested.last_day.slice(0, 4)}` : ''}: ${Math.round(tested.win_rate * 100)}% made money, and the average was ${(tested.avg_after_cost * 100).toFixed(2)}% a trade after costs.${tested.target_rate ? ` ${Math.round(tested.target_rate * 100)}% reached the target and ${Math.round(tested.stop_rate * 100)}% hit the stop.` : ''}${tested.losing_streak ? ` The longest run of losing days was ${tested.losing_streak}.` : ''}`
          : ''}
      </p>
    </div>
  );
}
