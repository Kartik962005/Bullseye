'use client';

import { useMemo, type ReactNode } from 'react';

import type { AskAiResponse, Backtest, MoversScan, RuleSaid, Scan, ScreenerResult, Trade } from '@/app/ask-ai/types';
import { Grid } from '@/components/site/Grid';
import { SumGrid } from '@/components/stocks/SumGrid';
import { Go } from '@/components/site/travel';
import { SharesTable } from '@/components/stocks/SharesTable';
import { columnsFromSql, fitting, rowOfScreen } from '@/lib/columns';
import { shareName } from '@/lib/share-names';
import { dayMonth, inr, longDay, pct as signed, priceText } from '@/lib/ui';

import { joined } from './Words';

// What comes with an answer: a test of a rule, the same on many shares, the biggest moves, a list.

type Maybe = number | null | undefined;
const has = (v: Maybe): v is number => typeof v === 'number' && Number.isFinite(v);
/** Large gains need no decimals: "+1,123%". */
const pct = (v: Maybe, digits = 1) => (!has(v) ? '' : Math.abs(v) < 1000 ? signed(v, digits) : `${v > 0 ? '+' : '−'}${inr(Math.abs(v), 0)}%`);
/** Green or red, and neither for a number that shows as 0. */
const tone = (v: Maybe, digits = 1) => (!has(v) || Number(v.toFixed(digits)) === 0 ? undefined : v > 0 ? 'up' : 'dn');
const short = (ticker: string) => ticker.replace(/\.(NS|BO)$/, '');
const whole = (v: number) => inr(v, 0);
const fullDay = (date: string) => `${longDay(date)} ${date.slice(0, 4)}`;

function Block({ title, side, children }: { title: string; side?: ReactNode; children?: ReactNode }) {
  return (
    <section className="rs">
      <h3>{title}</h3>
      {side && <p className="rsn">{side}</p>}
      {children}
    </section>
  );
}

function Numbers({ rows }: { rows: Array<[name: string, value: string, tone?: string]> }) {
  return (
    <dl className="nums">
      {rows
        .filter(([, value]) => value)
        .map(([name, value, colour]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd className={colour}>{value}</dd>
          </div>
        ))}
    </dl>
  );
}

/** The rule in words, and what was added to it. */
const Rule = ({ rule, assumed_exit: added }: RuleSaid) => (rule ? <p className="said">{joined(added ? `${rule} You did not say when to sell, so that part was added.` : rule)}</p> : null);

/** The time that a test covers and how its trades are made. */
const How = ({ data: { from, to, how }, more }: { data: RuleSaid; more?: string }) => (from && to ? <p className="note">{[`Tested from ${fullDay(from)} to ${fullDay(to)}.`, how, more].filter(Boolean).join(' ')}</p> : null);

function ShareCell({ ticker, symbol, name }: { ticker: string; symbol?: string; name?: string }) {
  return (
    <th scope="row">
      <Go href={`/stock/${encodeURIComponent(ticker.includes('.') ? ticker : `${ticker}.NS`)}`} prefetch={false}>
        {shareName(symbol || short(ticker), name)}
      </Go>
    </th>
  );
}

const Move = ({ value, digits }: { value: Maybe; digits?: number }) => <td className={tone(value, digits)}>{pct(value, digits)}</td>;

/** A day and, below it, the price of that day. */
const At = ({ day, price }: { day: string; price: string }) => (
  <>
    {day}
    <small>{price}</small>
  </>
);

function Trades({ trades, open, total, money }: { trades: Trade[]; open?: Trade | null; total: number; money: (v: number) => string }) {
  const shown = [...trades].reverse();
  const count = shown.length + Number(Boolean(open));
  if (!count) return null;
  return (
    <details>
      <summary>{count < total ? `Its last ${count} trades` : count === 1 ? 'Its only trade' : `All ${count} trades`}</summary>
      <Grid name="The trades" head={['Bought', 'Sold', 'Days', 'Result']}>
        {[...(open ? [open] : []), ...shown].map(trade => (
          <tr key={`${trade.buy_date} ${trade.sell_date}`}>
            <th scope="row">
              <At day={dayMonth(trade.buy_date, true)} price={money(trade.buy_price)} />
            </th>
            <td>{trade.sell_date && has(trade.sell_price) ? <At day={dayMonth(trade.sell_date, true)} price={money(trade.sell_price)} /> : <At day="Still open" price={has(trade.current_price) ? `${money(trade.current_price)} now` : ''} />}</td>
            <td>{trade.holding_days}</td>
            <Move value={trade.return_pct} />
          </tr>
        ))}
      </Grid>
      <p className="note">Each result is before costs.</p>
    </details>
  );
}

function Tested({ data, ticker }: { data: Backtest; ticker: string | null }) {
  const s = data.summary;
  const dollars = Boolean(ticker && !/\.(NS|BO)$/.test(ticker));
  const signal = data.current_signal?.toUpperCase();
  return (
    <Block title={`The rule on ${data.name ?? (ticker ? shareName(short(ticker)) : 'this share')}`}>
      <Rule {...data} />
      {s && (
        <Numbers
          rows={[
            ['The rule', pct(s.total_return_pct), tone(s.total_return_pct)],
            ['Just holding', pct(data.buy_and_hold_return_pct), tone(data.buy_and_hold_return_pct)],
            ['Trades', whole(s.total_trades)],
            ['Trades that won', `${s.wins} of ${s.total_trades}`],
            ['Average trade', pct(s.avg_return_per_trade_pct, 2), tone(s.avg_return_per_trade_pct, 2)],
            ['Deepest fall', pct(s.max_drawdown_pct), tone(s.max_drawdown_pct)],
          ]}
        />
      )}
      <How data={data} more={signal === 'BUY' ? 'Its rule for buying came true at the last close.' : signal === 'SELL' ? 'Its rule for selling came true at the last close.' : undefined} />
      {s && <Trades trades={data.trades ?? []} open={data.open_trade} total={s.total_trades} money={v => priceText(v, dollars ? '$' : '₹')} />}
    </Block>
  );
}

function Scanned({ data }: { data: Scan }) {
  const ofThem = (count: number) => `${whole(count)} of ${whole(data.traded)}`;
  return (
    <Block title={`The rule on ${data.partial ? `${whole(data.scanned)} of ` : ''}${data.shares ?? `${whole(data.scanned)} shares`}`}>
      <Rule {...data} />
      {data.traded > 0 && (
        <Numbers
          rows={[
            ['The rule, on average', pct(data.avg_total_return_pct), tone(data.avg_total_return_pct)],
            ['Just holding, on average', pct(data.avg_buy_hold_pct), tone(data.avg_buy_hold_pct)],
            ['Shares with a profit', ofThem(data.profitable)],
            ['Better than holding', ofThem(data.beat_buy_hold)],
            ['Trades', has(data.total_trades) ? whole(data.total_trades) : ''],
            ['Trades that won', has(data.win_rate) ? `${data.win_rate.toFixed(0)}%` : ''],
          ]}
        />
      )}
      <How data={data} />
      {data.rows.length > 0 && (
        <>
          {data.rows.length < data.traded && <h4>The {data.rows.length} shares it did best on</h4>}
          <Grid name="The shares" head={['Share', 'The rule', 'Just holding', 'Trades won']}>
            {data.rows.map(row => (
              <tr key={row.ticker}>
                <ShareCell {...row} />
                <Move value={row.total_return_pct} />
                <Move value={row.buy_hold_pct} />
                <td>
                  {row.wins ?? Math.round((row.win_rate * row.total_trades) / 100)} of {row.total_trades}
                </td>
              </tr>
            ))}
          </Grid>
        </>
      )}
    </Block>
  );
}

const OVER = { day: '', week: ' over the past week', month: ' over the past month' };

function Movers({ data }: { data: MoversScan }) {
  const falls = /declin|loser|lower/i.test(data.direction || '');
  const time = data.window ? OVER[data.window] : '';
  return (
    <Block
      title={`The biggest ${falls ? 'falls' : 'rises'}${time || (data.session_date ? ` on ${longDay(data.session_date)}` : '')}`}
      side={data.ready ? null : `${whole(data.coverage)} of ${whole(data.universe)} shares are checked so far. Ask again in a moment for the full list.`}
    >
      {data.rows.length > 0 && (
        <Grid name="The shares" head={['Share', 'Move', 'Price']}>
          {data.rows.map(row => (
            <tr key={row.ticker}>
              <ShareCell {...row} />
              <Move value={row.change_pct} digits={2} />
              <td>{inr(row.close)}</td>
            </tr>
          ))}
        </Grid>
      )}
    </Block>
  );
}

function Listed({ data }: { data: ScreenerResult }) {
  const rows = useMemo(() => (data.rows ?? []).filter(row => row.stock?.symbol).map(rowOfScreen), [data.rows]);
  const count = Math.max(data.count ?? 0, rows.length);
  const more = count > rows.length;
  if (data.table)
    return (
      <Block title={data.table.columns[0] === 'sector' ? 'By sector' : 'The numbers'} side={data.explanation}>
        <SumGrid table={data.table} />
      </Block>
    );
  if (!rows.length) return null;
  return (
    <section className="rs lst">
      <SharesTable level={3} title={fitting(count, data.more)} rows={rows} columns={columnsFromSql(data.columns)} empty={null} />
      <p className="note">
        {data.explanation && `${data.explanation.replace(/([^.!?])$/, '$1.')} `}
        {more && `The first ${rows.length} are here. `}
        {data.sql && (
          <Go className="lk" href={`/screens?sql=${encodeURIComponent(data.sql)}`}>
            {more ? `See all ${count} on the Stocks page` : 'Open this list on the Stocks page'}
          </Go>
        )}
      </p>
    </section>
  );
}

/** Whether the rule of an answer has been saved for the emails. */
export type RuleState = 'new' | 'saving' | 'saved';

function ByEmail({ data, rule, onSave }: { data: Partial<AskAiResponse>; rule: RuleState; onSave: () => void }) {
  const { alertable, quality } = data.strategy_alert!;
  if (!alertable || !data.strategy_json) return <Block title="No email for this rule" side={quality?.reason} />;
  return (
    <Block title="Get an email when it fires" side={`${quality?.reason ?? ''} It is checked after every trading day.`}>
      <button type="button" className="btn2" disabled={rule !== 'new'} onClick={onSave}>
        {{ new: 'Save this rule', saving: 'Saving', saved: 'Saved' }[rule]}
      </button>
    </Block>
  );
}

export function Results({ data, rule, onSave }: { data: Partial<AskAiResponse>; rule: RuleState; onSave: () => void }) {
  const { mode, scan } = data;
  return (
    <>
      {data.backtest && <Tested data={data.backtest} ticker={data.target_stock ?? null} />}
      {scan && mode === 'movers' && <Movers data={scan as MoversScan} />}
      {scan && (mode === 'cross_scan' || mode === 'strategy') && <Scanned data={scan as Scan} />}
      {data.screener && mode === 'screener' && <Listed data={data.screener} />}
      {data.strategy_alert && <ByEmail data={data} rule={rule} onSave={onSave} />}
    </>
  );
}
