'use client';

import useSWR from 'swr';

import { fetcher } from '@/lib/api';
import { orderPrice, priceText } from '@/lib/ui';

/** The parts of the market server's analysis that this section shows. */
type Analysis = {
  error?: string;
  verdict?: string;
  signal_status?: string;
  entry?: number | null;
  target?: number | null;
  stop_loss?: number | null;
  risk_notes?: string[];
  model_probability?: number | null;
  estimated_days?: number | null;
};

/** The trade it found, if any. The price levels decide the side, whatever the verdict is called. */
function tradeIn({ verdict = '', signal_status: status, entry, target, stop_loss: stop }: Analysis) {
  if (status === 'no_trade' || /^hold$/i.test(verdict.trim()) || !entry || !target || !stop) return null;
  const buy = target > entry && stop < entry;
  return buy || (target < entry && stop > entry) ? { buy, entry, target, stop } : null;
}

/** The reasons of the older model, in plain words. */
function plain(note: string) {
  const below = note.match(/^(.+?) is ([\d.]+)% below threshold$/);
  if (below) {
    const what = { 'directional edge': 'The direction', 'chart setup quality': 'The chart pattern', 'expected reward after costs': 'The likely reward' }[below[1].toLowerCase()] ?? below[1][0].toUpperCase() + below[1].slice(1);
    const short = Math.round(Number(below[2]));
    return short >= 100 ? `${what} does not come near what a trade needs` : `${what} is ${short}% short of what a trade needs`;
  }
  const known: Record<string, string> = { 'no clear directional edge': 'There is no clear direction', 'high spread': 'The gap between the buying and selling price is wide' };
  return known[note.toLowerCase()] ?? note[0].toUpperCase() + note.slice(1);
}

/** The older model that looks for trades of several days, kept apart from the evening calls. */
export function ShareCheck({ ticker, currency }: { ticker: string; currency: string }) {
  const { data, error } = useSWR<Analysis>(`/api/v1/analyze/${encodeURIComponent(ticker)}`, fetcher, { revalidateOnFocus: false, dedupingInterval: 10 * 60_000, errorRetryCount: 1 });
  if (error || data?.error) return null;

  const trade = data ? tradeIn(data) : null;
  const order = (price: number) => priceText(currency === '₹' ? orderPrice(price) : price, currency);
  const notes = [...new Set((data?.risk_notes ?? []).map(plain))].slice(0, 3);
  return (
    <section className="wrap rat chk">
      <div className="two">
        <h2>{!data ? 'Looking for a trade of a few days' : trade ? `A ${trade.buy ? 'buying' : 'selling'} setup for the next days` : 'No trade of a few days here'}</h2>
        <div>
          <p>
            {!data
              ? 'This takes a few seconds.'
              : trade
                ? `Our older model sees one${typeof data.model_probability === 'number' ? ` and gives it a ${Math.round(data.model_probability * 100)}% chance of reaching its target before its stop` : ''}.`
                : `Our older model looks for trades that last several days, and it finds none here. ${notes.length ? `${notes.join('. ')}.` : ''}`}
          </p>
          <p className="note">It works apart from the evening calls and has not passed the same tests.</p>
        </div>
      </div>
      {trade && (
        <dl className="nums">
          <div>
            <dt>{trade.buy ? 'Buy near' : 'Sell near'}</dt>
            <dd>{order(trade.entry)}</dd>
          </div>
          <div>
            <dt>Stop</dt>
            <dd>{order(trade.stop)}</dd>
          </div>
          <div>
            <dt>Target</dt>
            <dd>{order(trade.target)}</dd>
          </div>
          <div>
            <dt>Give it</dt>
            <dd>{data?.estimated_days ? `${data.estimated_days} days` : 'A few days'}</dd>
          </div>
        </dl>
      )}
    </section>
  );
}
