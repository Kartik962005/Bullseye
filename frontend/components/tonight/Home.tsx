'use client';

import { useRouter } from 'next/navigation';
import { useEffect } from 'react';
import useSWR from 'swr';

import { Closing } from '@/components/site/Closing';
import { Go } from '@/components/site/travel';
import { loadSessionLevels, notReadyMessage, sessionContext, type LiveRecord, type PlanStats } from '@/lib/daily-picks';
import { sinceText, type Tonight } from '@/lib/tonight';
import { useClock, useTonight } from '@/lib/tonight-client';
import { glide, weekday } from '@/lib/ui';
import { Bars, Tallies } from './Bars';
import { Day } from './Day';
import { Hero } from './Hero';
import { Look } from './Look';
import { Quiet } from './Quiet';
import { Trio } from './Trio';

export function Home({ first, shares }: { first: Tonight; shares: number }) {
  const { tonight, failed } = useTonight(first);
  const list = tonight ?? first;
  const clock = useClock();
  const today = clock?.today ?? list.today;
  const { target, calls } = list;
  // A list whose session is over is history, not tonight's calls.
  const over = Boolean(clock && target && target < clock.sessionDate);
  const ready = Boolean(target && calls.length && !over);

  const trading = ready && clock?.phase === 'open' && clock.today === target;
  const { data: levels } = useSWR(trading ? `levels:${calls.map(call => call.symbol).join()}` : null, () => loadSessionLevels(calls.map(call => call.symbol)), {
    refreshInterval: 60_000,
  });

  // Links from before share pages had addresses of their own.
  const router = useRouter();
  useEffect(() => {
    const ticker = new URLSearchParams(window.location.search).get('ticker');
    if (ticker) router.replace(`/stock/${encodeURIComponent(ticker)}`);
  }, [router]);

  return (
    <main id="main" tabIndex={-1}>
      {ready && target ? (
        <>
          <Hero key={`${list.id}:${calls.map(call => call.symbol).join()}`} tonight={list} today={today} target={target} />
          <Trio calls={calls} target={target} levels={levels} />
          <Day tested={list.tested} />
        </>
      ) : (
        <Waiting list={list} over={over} failed={failed} known={Boolean(clock)} />
      )}
      {list.record?.plan && list.record.plan.taken > 0 && <Record record={list.record} plan={list.record.plan} tested={list.tested} names={list.names} />}
      <Look shares={shares} />
      <Closing />
    </main>
  );
}

function Waiting({ list, over, failed, known }: { list: Tonight; over: boolean; failed: boolean; known: boolean }) {
  const none = Boolean(list.id && list.target && !over);
  const session = known ? sessionContext() : null;
  return (
    <Quiet title={none ? `No calls for ${weekday(list.target!)}` : 'The next calls are on their way'} closes={list.nifty} key={list.nifty?.dates.at(-1) ?? 'none'}>
      <p className="why">
        {none ? (list.note ?? 'Nothing cleared the bar our tests set, so the list stays empty tonight.') : failed ? 'The calls did not load. We try again every few seconds.' : session ? notReadyMessage(session) : 'They are made after the market closes.'}
      </p>
      <div className="acts">
        <a className="btn" href="#email" onClick={event => (event.preventDefault(), glide(document.getElementById('email')!.getBoundingClientRect().top + window.scrollY, 1100))}>
          Get them by email
        </a>
      </div>
    </Quiet>
  );
}

function Record({ record, plan, tested, names }: { record: LiveRecord; plan: NonNullable<LiveRecord['plan']>; tested: PlanStats | null; names: Record<string, string> }) {
  const gain = plan.avg_pct ?? 0;
  const size = `${Math.abs(gain).toFixed(2)}%`;
  return (
    <section className="wrap rec">
      <div className="two">
        <h2>
          {plan.wins.toLocaleString('en-IN')} of {plan.taken.toLocaleString('en-IN')} calls made money
        </h2>
        <div>
          <p>
            That is since {sinceText(record.since)}. After costs, a call {gain >= 0 ? 'made' : 'lost'} {size} on average.{' '}
            {gain < 0 ? 'We show it either way.' : gain < 0.15 ? 'The gain is thin so far, and we show it either way.' : 'Some days lose, and we show those too.'}
          </p>
          <Go className="lk" href="/record">
            See every call
          </Go>
        </div>
      </div>
      <Bars record={record} names={names} />
      <Tallies record={record} tested={tested} />
    </section>
  );
}
