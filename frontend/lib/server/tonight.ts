import 'server-only';

import { STOCKS } from '@/app/stocks';
import type { LiveRecord, Pick, PickRun, PlanStats } from '@/lib/daily-picks';
import { sessionContext } from '@/lib/daily-picks';
import { huesFor } from '@/lib/hues';
import { shareName } from '@/lib/share-names';
import { HERO_SESSIONS, type Call, type Tonight } from '@/lib/tonight';
import { orderPrice } from '@/lib/ui';
import { fromBackend, isBuilding } from './backend';

type Bar = { date: string; close: number | null };
type Series = { dates: string[]; closes: number[] };

/** Every risk level gets the same calls; the full list is stored under this one. */
const LIST = '/api/v1/signals/today?market=NSE&risk_level=Aggressive&signal_type=1-day';

async function closesOf(ticker: string, upTo: string | null, lastClose?: number): Promise<Series> {
  const bars = await fromBackend<Bar[]>(`/api/v1/chart/${encodeURIComponent(ticker)}?range=1y`, { next: { revalidate: 1800 } });
  const kept = bars.filter(bar => typeof bar.close === 'number' && (!upTo || bar.date.slice(0, 10) <= upTo));
  const dates = kept.map(bar => bar.date.slice(0, 10));
  const closes = kept.map(bar => bar.close as number);
  // The plan is priced from this close, so the line has to end exactly there.
  if (upTo && lastClose) {
    if (dates.at(-1) === upTo) closes[closes.length - 1] = lastClose;
    else {
      dates.push(upTo);
      closes.push(lastClose);
    }
  }
  if (closes.length < 30) throw new Error(`Too little history for ${ticker}`);
  return { dates: dates.slice(-HERO_SESSIONS), closes: closes.slice(-HERO_SESSIONS).map(v => Number(v.toFixed(2))) };
}

function toCall(pick: Pick & { sector?: string | null }, series: Series, hue: Call['hue']): Call {
  const forecast = pick.explanation_json!.forecast!;
  const plan = forecast.plan;
  const sell = pick.direction === 'SELL';
  const close = forecast.reference_close;
  const stopPct = plan?.stop_pct ?? Math.abs(sell ? forecast.q90 : forecast.q10);
  return {
    symbol: pick.symbol,
    ticker: `${pick.symbol}.NS`,
    name: shareName(pick.symbol, pick.company_name),
    sector: pick.sector ?? '',
    hue,
    side: pick.direction,
    close,
    chance: Number(((forecast.p_call ?? pick.confidence) * 100).toFixed(1)),
    sellAt: sell && plan ? orderPrice(plan.skip_below) : null,
    stop: orderPrice(plan?.stop_price ?? forecast.stop_price ?? close * (sell ? 1 + stopPct : 1 - stopPct)),
    target: plan?.target_price ? orderPrice(plan.target_price) : null,
    stopPct,
    targetPct: plan?.target_pct ?? null,
    targetShare: plan?.target_share ?? 1,
    skipGap: plan?.skip_gap ?? null,
    usualDay: plan?.day_range ?? null,
    usualClose: plan?.usual_close_pct ?? null,
    cost: plan?.cost ?? 0.0015,
    low: forecast.low_price,
    high: forecast.high_price,
    dates: series.dates,
    closes: series.closes,
    facts: (forecast.context ?? pick.explanation_json?.reasons ?? []).slice(0, 4),
    news: (forecast.news?.stories ?? []).slice(0, 3).map(story => ({
      title: story.title,
      source: story.source ?? '',
      url: /^https:\/\//.test(story.url ?? '') ? (story.url as string) : null,
      published: story.published ?? null,
    })),
    inTheNews: Boolean(forecast.news?.big_news),
  };
}

/** Names by NSE code, and by the code a company had when it was called. */
const COMPANY = new Map<string, string>(
  STOCKS.filter(stock => stock.exchange === 'NSE').flatMap(stock => [stock.symbol, stock.was ?? stock.symbol].map(code => [code, stock.name] as [string, string])),
);
const namesIn = (record: LiveRecord | null) =>
  Object.fromEntries([...new Set((record?.sessions ?? []).flatMap(session => session.calls.map(call => call.symbol)))].map(symbol => [symbol, shareName(symbol, COMPANY.get(symbol))]));

const nothingYet = (note: string | null): Tonight => {
  const { today } = sessionContext();
  return { id: null, at: new Date().toISOString(), today, target: null, dataDate: null, model: null, calls: [], note, typical: null, record: null, tested: null, names: {}, nifty: null };
};

async function ask(fresh: boolean): Promise<Tonight> {
  const { model_run: run, signals } = await fromBackend<{ model_run: PickRun | null; signals: Array<Pick & { sector?: string | null }> }>(
    LIST,
    fresh ? { cache: 'no-store' } : { next: { revalidate: 60 } },
  );
  const summary = run?.summary;
  const dataDate = summary?.data_date ?? run?.run_date ?? null;
  const picks = signals.filter(signal => signal.explanation_json?.forecast);
  const hues = huesFor(picks.map(pick => pick.sector));
  const [calls, nifty] = await Promise.all([
    Promise.all(picks.map(async (pick, i) => toCall(pick, await closesOf(`${pick.symbol}.NS`, dataDate, pick.explanation_json!.forecast!.reference_close), hues[i]))),
    picks.length ? null : closesOf('^NSEI', dataDate).catch(() => null),
  ]);
  const typical = summary?.typical_p_beat;
  const record = (summary?.live_record as LiveRecord | null | undefined) ?? null;
  return {
    id: run?.id ?? null,
    at: new Date().toISOString(),
    today: sessionContext().today,
    target: run?.target_date ?? null,
    dataDate,
    model: run?.model_version ?? null,
    calls,
    note: calls.length ? null : (summary?.withheld_reason ?? summary?.side_notes?.sell ?? summary?.side_notes?.buy ?? null),
    typical: typeof typical === 'number' ? Math.round((1 - typical) * 100) : null,
    record,
    tested: (summary?.publish?.sell?.plan as PlanStats | null | undefined) ?? null,
    names: namesIn(record),
    nifty,
  };
}

/** How long a build goes on asking. With its last try it stays under staticPageGenerationTimeout in next.config.ts. */
const BUILD_ASKS_FOR = 120_000;

/**
 * The calls for the next session with their charts. `fresh` skips the server's
 * cache. A failure throws, so a page that is already good stays up. A build has no
 * such page: what it writes stands on the site until the page is made again. The
 * backend is small and may be busy or just starting, so the build asks again for two
 * minutes, and only then takes an empty answer, which the browser fills in.
 */
export async function getTonight({ fresh = false } = {}): Promise<Tonight> {
  const started = Date.now();
  for (;;) {
    try {
      return await ask(fresh);
    } catch (error) {
      if (!isBuilding()) throw error;
      console.warn(`[tonight] the backend did not answer during the build: ${error instanceof Error ? error.message : error}`);
      if (Date.now() - started > BUILD_ASKS_FOR) return nothingYet(null);
      await new Promise(done => setTimeout(done, 5000));
    }
  }
}
