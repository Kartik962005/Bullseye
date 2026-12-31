'use client';

import { useEffect, useRef } from 'react';

import { useSeen } from '@/components/site/Seen';
import type { PlanStats } from '@/lib/daily-picks';
import { useClock } from '@/lib/tonight-client';
import { lerp } from '@/lib/ui';

const pct = (rate: number) => `${Math.round(rate * 100)}%`;

function stops(tested: PlanStats | null) {
  const hits =
    tested && tested.stop_rate
      ? ` In our tests the stop was hit on ${pct(tested.stop_rate)} of sells${tested.target_rate ? ` and the target on ${pct(tested.target_rate)}` : ''}.`
      : '';
  const half = Boolean(tested?.target_share && tested.target_share < 1);
  return [
    { at: 540, time: '9:00 AM', text: 'Place the sell order. It fills at the official opening price, or not at all.' },
    { at: 555, time: '9:15 AM', text: `If it filled, add the stop, and the target${half ? ' for half of the shares' : ''}. If it did not, skip that share for the day.` },
    { at: 735, time: 'Through the day', text: `${half ? 'When a target fills, cut that stop to the shares that are left.' : 'Leave it alone.'}${hits}` },
    { at: 915, time: '3:15 PM', text: 'Buy back whatever is still open, and cancel the other orders.' },
    { at: 1080, time: '6:00 PM', text: 'Read the next calls. They come by email after the close.' },
  ];
}

const clockText = (minutes: number) => {
  const h = Math.floor(minutes / 60);
  return `${((h + 11) % 12) + 1}:${String(minutes % 60).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
};

/** What to do and when. On a trading day the dot stands at the time it is now in India. */
export function Day({ tested }: { tested: PlanStats | null }) {
  const ref = useRef<HTMLOListElement>(null);
  const now = useRef<HTMLLIElement>(null);
  const clock = useClock();
  const minutes = clock && clock.phase !== 'closed_day' ? clock.minutes : null;
  const rows = stops(tested);
  useSeen(ref);

  useEffect(() => {
    if (minutes === null) return;
    const strip = ref.current!;
    const times = [540, 555, 735, 915, 1080];
    const place = () => {
      const spots = [...strip.querySelectorAll<HTMLElement>('li:not(.now)')].map(li => [li.offsetLeft, li.offsetTop]);
      let i = 0;
      while (i < 4 && minutes >= times[i + 1]) i++;
      const u = minutes <= times[0] || i >= 4 ? 0 : (minutes - times[i]) / (times[i + 1] - times[i]);
      const [a, b] = [spots[i], spots[Math.min(4, i + 1)]];
      const x = lerp(a[0], b[0], u);
      now.current!.style.transform = `translate(${x}px,${lerp(a[1], b[1], u)}px)`;
      strip.style.setProperty('--p', spots[4][0] ? `${x}px` : '0px');
    };
    place();
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [minutes]);

  return (
    <section className="wrap day">
      <h2>What to do, and when</h2>
      {clock && <p className="sub nowp">{minutes === null ? 'The market is closed today.' : `It is ${clockText(minutes)} in India now.`}</p>}
      <ol className="strip" ref={ref}>
        <li className="now" ref={now} aria-hidden="true" hidden={minutes === null}>
          <i />
          <span>{minutes === null ? '' : `Now, ${clockText(minutes)}`}</span>
        </li>
        {rows.map(row => (
          <li key={row.time}>
            <h3>{row.time}</h3>
            <p>{row.text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
