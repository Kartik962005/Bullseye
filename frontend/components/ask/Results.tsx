'use client';

import type { ReactNode } from 'react';

import type { AskAiResponse, Backtest, MoversScan, Scan, ScreenerResult } from '@/app/ask-ai/types';
import { Go } from '@/components/site/travel';
import { shareName } from '@/lib/share-names';
import { dayMonth, inr, pct as signed } from '@/lib/ui';

// What comes with an answer: a test of a rule, a scan, the day's movers, a list.

type Maybe = number | null | undefined;
const has = (v: Maybe): v is number => typeof v === 'number' && Number.isFinite(v);
const pct = (v: Maybe, digits = 1) => (has(v) ? signed(v, digits) : '');
const tone = (v: Maybe) => (!has(v) || v === 0 ? undefined : v > 0 ? 'up' : 'dn');
const short = (ticker: string) => ticker.replace(/\.(NS|BO)$/, '');
const day = (date: string) => (/^\d{4}-\d{2}-\d{2}/.test(date) ? dayMonth(date, true) : date);

function Block({ title, side, children }: { title: string; side?: ReactNode; children: ReactNode }) {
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

function Rule({ buy, sell }: { buy?: string; sell?: string }) {
  if (!buy && !sell) return null;
  return (
    <p className="rule">
      {buy && (
        <>
          Buys when <code>{buy}</code>
        </>
      )}
      {buy && sell ? ', ' : ''}
      {sell && (
        <>
          {buy ? 'sells' : 'Sells'} when <code>{sell}</code>
        </>
      )}
      .
    </p>
  );
}

function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="sideways">
      <table className="tb2">
        <thead>
          <tr>
            {head.map(name => (
              <th key={name} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function ShareCell({ ticker, symbol, name }: { ticker: string; symbol?: string; name?: string }) {
  const sym = symbol || short(ticker);
  return (
    <th scope="row">
      <Go href={`/stock/${encodeURIComponent(ticker.includes('.') ? ticker : `${ticker}.NS`)}`} prefetch={false}>
        {shareName(sym, name)}
      </Go>
    </th>
  );
}

const Cell = ({ value, digits }: { value: Maybe; digits?: number }) => <td className={tone(value)}>{pct(value, digits)}</td>;

function Tested({ data, ticker }: { data: Backtest; ticker: string | null }) {
  const s = data.summary;
  const signal = (data.current_signal || '').toUpperCase();
  const trades = data.trades?.slice(-12).reverse() ?? [];
  return (
    <Block
      title={`The rule${ticker ? ` on ${shareName(short(ticker))}` : ''}, tested`}
      side={signal === 'BUY' || signal === 'SELL' ? `On the latest prices the rule says ${signal.toLowerCase()}.` : signal ? 'On the latest prices the rule says nothing new.' : null}
    >
      <Rule buy={data.buy_expr} sell={data.sell_expr} />
      {s ? (
        <Numbers
          rows={[
            ['The rule made', pct(s.total_return_pct), tone(s.total_return_pct)],
            ['Just holding made', pct(data.buy_and_hold_return_pct), tone(data.buy_and_hold_return_pct)],
            ['Trades', String(s.total_trades)],
            ['Trades that won', `${s.win_rate}%`],
            ['Average trade', pct(s.avg_return_per_trade_pct, 2), tone(s.avg_return_per_trade_pct)],
            ['Deepest fall', pct(s.max_drawdown_pct), has(s.max_drawdown_pct) && s.max_drawdown_pct !== 0 ? 'dn' : undefined],
            ['Won for each 1 lost', has(s.profit_factor) ? s.profit_factor.toFixed(2) : ''],
          ]}
        />
      ) : (
        <p>{data.warning || 'This rule never made a trade in the test period.'}</p>
      )}
      {trades.length > 0 && (
        <details>
          <summary>The last {trades.length} trades</summary>
          <Table head={['Bought', 'Sold', 'Days', 'Result']}>
            {trades.map((trade, i) => (
              <tr key={i}>
                <th scope="row">
                  {day(trade.buy_date)} at {inr(trade.buy_price)}
                </th>
                <td>
                  {day(trade.sell_date)} at {inr(trade.sell_price)}
                </td>
                <td>{trade.holding_days}</td>
                <Cell value={trade.return_pct} />
              </tr>
            ))}
          </Table>
        </details>
      )}
    </Block>
  );
}

function Scanned({ data }: { data: Scan }) {
  return (
    <Block title="The rule on every share" side={data.partial ? `Only ${inr(data.scanned, 0)} of ${inr(data.universe ?? data.scanned, 0)} shares were done in time. Ask again to go on.` : null}>
      <Rule buy={data.buy_expr} sell={data.sell_expr} />
      <Numbers
        rows={[
          ['Shares tested', inr(data.scanned, 0)],
          ['Made a trade', inr(data.traded, 0)],
          ['Ended in profit', `${inr(data.profitable, 0)} of ${inr(data.traded, 0)}`],
          ['Beat just holding', `${inr(data.beat_buy_hold, 0)} of ${inr(data.traded, 0)}`],
          ['Average result', pct(data.avg_total_return_pct), tone(data.avg_total_return_pct)],
        ]}
      />
      {data.rows.length > 0 && (
        <Table head={['Share', 'The rule', 'Holding', 'Difference', 'Trades', 'Won']}>
          {data.rows.slice(0, 15).map(row => (
            <tr key={row.ticker}>
              <ShareCell {...row} />
              <Cell value={row.total_return_pct} />
              <Cell value={row.buy_hold_pct} />
              <Cell value={row.alpha_pct} />
              <td>{row.total_trades}</td>
              <td>{row.win_rate}%</td>
            </tr>
          ))}
        </Table>
      )}
    </Block>
  );
}

function Movers({ data }: { data: MoversScan }) {
  const falls = /declin|loser|lower/i.test(data.direction || '');
  return (
    <Block
      title={`Biggest ${falls ? 'falls' : 'rises'}${data.session_date ? ` on ${day(data.session_date)}` : ''}`}
      side={data.ready ? `From ${inr(data.universe, 0)} shares.` : `${inr(data.coverage, 0)} of ${inr(data.universe, 0)} shares checked so far. Ask again in a moment for the full list.`}
    >
      {data.rows.length > 0 && (
        <Table head={['Share', 'Move', 'Close']}>
          {data.rows.slice(0, 15).map(row => (
            <tr key={row.ticker}>
              <ShareCell {...row} />
              <Cell value={row.change_pct} digits={2} />
              <td>{inr(row.close)}</td>
            </tr>
          ))}
        </Table>
      )}
    </Block>
  );
}

function Listed({ data }: { data: ScreenerResult }) {
  const rows = (data.rows ?? []).filter(row => row.stock?.ticker || row.stock?.symbol);
  return (
    <Block title={rows.length ? `${rows.length} ${rows.length === 1 ? 'share fits' : 'shares fit'}` : 'No share fits every rule'} side={data.matchedRules?.length ? `${data.matchedRules.slice(0, 6).join(', ')}.` : null}>
      {rows.length > 0 && (
        <Table head={['Share', 'P/E', 'ROE', 'Debt to equity', 'Sales growth', 'One year', 'Market value']}>
          {rows.slice(0, 20).map((row, i) => (
            <tr key={i}>
              <ShareCell ticker={(row.stock!.ticker || row.stock!.symbol)!} symbol={row.stock!.symbol} name={row.stock!.name} />
              <td>{has(row.pe) ? row.pe.toFixed(1) : ''}</td>
              <td>{has(row.roe) ? `${row.roe.toFixed(1)}%` : ''}</td>
              <td>{has(row.debtToEquity) ? row.debtToEquity.toFixed(2) : ''}</td>
              <Cell value={row.revenueGrowth3Yr} />
              <Cell value={row.technical?.return1yPct} digits={0} />
              <td>{has(row.marketCapCr) ? `₹${inr(row.marketCapCr, 0)} cr` : ''}</td>
            </tr>
          ))}
        </Table>
      )}
    </Block>
  );
}

function Rules({ data, saving, onSave }: { data: Partial<AskAiResponse>; saving: boolean; onSave: () => void }) {
  const alert = data.strategy_alert!;
  const stats = data.mode === 'strategy' ? alert.stats : undefined;
  return (
    <>
      {stats && (
        <Block title="The rule across the market" side={!alert.alertable ? alert.quality?.reason : null}>
          <Numbers
            rows={[
              ['Trades', inr(Number(stats.trades ?? 0), 0)],
              ['Trades that won', `${Number(stats.win_rate ?? 0).toFixed(1)}%`],
              ['Average trade', pct(Number(stats.avg_return_per_trade ?? 0), 2), tone(Number(stats.avg_return_per_trade ?? 0))],
              ['Deepest fall', pct(Number(stats.max_drawdown ?? 0)), 'dn'],
            ]}
          />
        </Block>
      )}
      {alert.alertable && data.strategy_json && (
        <Block title="Get an email when it fires" side={alert.quality?.reason || 'This rule passed our quality checks.'}>
          <button type="button" className="btn2" disabled={saving} onClick={onSave}>
            {saving ? 'Saving' : 'Save this rule'}
          </button>
        </Block>
      )}
    </>
  );
}

export function Results({ data, saving, onSave }: { data: Partial<AskAiResponse>; saving: boolean; onSave: () => void }) {
  return (
    <>
      {data.backtest && <Tested data={data.backtest} ticker={data.target_stock ?? null} />}
      {data.strategy_alert && <Rules data={data} saving={saving} onSave={onSave} />}
      {data.mode === 'movers' && data.scan && <Movers data={data.scan as MoversScan} />}
      {data.mode === 'cross_scan' && data.scan && <Scanned data={data.scan as Scan} />}
      {data.mode === 'screener' && data.screener && <Listed data={data.screener} />}
    </>
  );
}
