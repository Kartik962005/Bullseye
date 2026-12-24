'use client';

import { useMemo, useRef, useState, type PointerEvent } from 'react';

import { STUDIES, studyOf, type StudyLine } from '@/lib/studies';
import { clamp, dayMonth, longDay, monthName } from '@/lib/ui';
import { dayOf, useBars } from './bars';

const DAYS = 120;
const [W, H] = [1000, 300];

/** One indicator at a time under the chart, with a sentence that says how to read it. */
export function ShareStudies({ ticker }: { ticker: string }) {
  const { data } = useBars(ticker, '1y');
  const [id, setId] = useState(STUDIES[0].id);
  const [at, setAt] = useState<number | null>(null);
  const area = useRef<HTMLDivElement>(null);
  const study = useMemo(() => (data ? studyOf(id, data) : null), [data, id]);
  if (data && !study) return null;

  const from = study ? Math.max(0, study.dates.length - DAYS) : 0;
  const dates = study ? study.dates.slice(from).map(dayOf) : [];
  const lines = study?.lines.map(line => ({ ...line, values: line.values.slice(from) })).filter(line => line.values.some(v => v !== null)) ?? [];
  const known = lines.flatMap(line => line.values.filter((v): v is number => v !== null));
  let [low, high] = study?.range ?? [Math.min(...known, ...(study?.levels ?? [])), Math.max(...known, ...(study?.levels ?? []))];
  if (lines.some(line => line.bars)) low = 0;
  if (high === low) [low, high] = [low - 1, high + 1];
  const x = (i: number) => (i / Math.max(1, dates.length - 1)) * W;
  const y = (v: number) => H - 8 - ((v - low) / (high - low)) * (H - 16);

  const path = (line: StudyLine) => {
    if (line.bars) {
      const half = (W / dates.length) * 0.32;
      return line.values.map((v, i) => (v === null ? '' : `M${(x(i) - half).toFixed(1)} ${H}V${y(v).toFixed(1)}h${(half * 2).toFixed(1)}V${H}z`)).join('');
    }
    let open = false;
    return line.values
      .map((v, i) => {
        if (v === null) return (open = false), '';
        const step = `${open ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`;
        open = true;
        return step;
      })
      .join('');
  };

  const read = (event: PointerEvent) => {
    const box = area.current!.getBoundingClientRect();
    setAt(Math.round(clamp((event.clientX - box.left) / box.width) * (dates.length - 1)));
  };
  const index = at !== null && at < dates.length ? at : null;
  const months = dates.flatMap((date, i) => (i > 3 && i < dates.length - 6 && date.slice(0, 7) !== dates[i - 1].slice(0, 7) ? [[i, monthName(date)] as const] : []));

  return (
    <section className="wrap rat">
      <div className="lh big">
        <h2>Indicators</h2>
        <label className="sel">
          <span>Show</span>
          <select value={id} onChange={event => (setId(event.target.value), setAt(null))}>
            {STUDIES.map(item => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="says" aria-live="polite">
        {study?.says ?? 'Loading the last year of prices.'}
      </p>
      <div className="study" onPointerMove={read} onPointerDown={read} onPointerLeave={() => setAt(null)}>
        <div className="sa" ref={area}>
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
            {study?.levels.map(level => <path key={level} className="lvl" d={`M0 ${y(level).toFixed(1)}H${W}`} />)}
            {lines.map(line => (
              <path key={line.name} className={line.bars ? 'brs' : line.quiet ? 'qt' : undefined} d={path(line)} />
            ))}
          </svg>
          {study?.levels.map(level => (
            <span key={level} className="sl" style={{ top: `${(y(level) / H) * 100}%` }}>
              {level}
            </span>
          ))}
          {index !== null && <i className="sx" style={{ left: `${(x(index) / W) * 100}%` }} />}
        </div>
        <div className="sm" aria-hidden="true">
          {months.map(([i, name]) => (
            <span key={i} style={{ left: `${(x(i) / W) * 100}%` }}>
              {name}
            </span>
          ))}
        </div>
      </div>
      <p className="sk2">
        {study && (index !== null ? longDay(dates[index]) : `Last value, ${dayMonth(dates[dates.length - 1])}`)}
        {lines.map(line => {
          const value = line.values[index ?? line.values.length - 1];
          return (
            <span key={line.name} className={line.quiet ? 'qt' : undefined}>
              {line.name} <b>{value === null ? 'none yet' : study!.show(value)}</b>
            </span>
          );
        })}
      </p>
    </section>
  );
}
