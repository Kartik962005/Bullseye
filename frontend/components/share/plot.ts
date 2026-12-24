import { createLine, type LineView } from '@/lib/line';
import { clamp, dayMonth, ease, isStill, loop, monthName, tabBarHeight } from '@/lib/ui';

// The price line at the top of a share's page (and of the home page on a night
// without calls). Any series can turn into any other: another period, today's
// minutes, all years.

export type Series = {
  closes: number[];
  /** ISO days; for minutes, ISO times in UTC as the server sends them. */
  dates: string[];
  minutes?: boolean;
};

export type PlotParts = { box: HTMLElement; canvas: HTMLCanvasElement; head: HTMLElement; scrub: HTMLElement; bar: HTMLElement };
/** The point being read, or null when the reader has let go. */
export type PlotRead = (index: number | null) => void;

/** Minutes after midnight in India. */
export const indiaMinutes = (iso: string) => {
  const d = new Date(/Z|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  return (d.getUTCHours() * 60 + d.getUTCMinutes() + 330) % 1440;
};
export const indiaTime = (iso: string) => {
  const m = indiaMinutes(iso);
  const h = Math.floor(m / 60);
  return `${((h + 11) % 12) + 1}:${String(m % 60).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
};

function marksOf({ dates, minutes }: Series, n: number, narrow: boolean): Array<[number, string]> {
  const N = dates.length;
  const out: Array<[number, string]> = [];
  if (minutes) {
    let before = -1;
    dates.forEach((date, i) => {
      const hour = Math.floor(indiaMinutes(date) / 60);
      if (hour !== before && before >= 0 && (!narrow || hour % 2 === 0)) out.push([i, `${((hour + 11) % 12) + 1} ${hour < 12 ? 'AM' : 'PM'}`]);
      before = hour;
    });
    return out;
  }
  if (n <= 30) {
    for (let i = N - 3; i > N - n; i -= narrow ? 7 : 5) out.push([i, dayMonth(dates[i])]);
    return out;
  }
  const years = Date.parse(dates[N - 1]) - Date.parse(dates[Math.max(0, N - n)]) > 800 * 86400000;
  const step = years ? Math.ceil(new Set(dates.map(d => d.slice(0, 4))).size / (narrow ? 4 : 9)) : 1;
  let before = '';
  dates.forEach((date, i) => {
    const part = date.slice(0, years ? 4 : 7);
    if (part === before) return;
    const shown = years ? Number(part) % step === 0 : n < 200 || !narrow || Number(part.slice(5)) % 2 === 1;
    if (before && shown) out.push([i, years ? part : monthName(date)]);
    before = part;
  });
  return out;
}

export function createPlot({ box, canvas, head, scrub, bar }: PlotParts, onRead: PlotRead) {
  const still = isStill();
  const line = createLine(canvas);
  let series: Series | null = null;
  let n = 0;
  let W = 0;
  let H = 0;
  let narrow = false;
  let top = 0;
  let bottom = 0;
  let hot: number | null = null;
  let key = -1;
  let was: number | null = null;
  let intro = still ? 1 : 0;
  let monthA = 1;
  let next: Array<[number, string]> | null = null;

  const measure = () => {
    W = document.documentElement.clientWidth;
    H = box.offsetHeight;
    narrow = W <= 860;
    bottom = H - (narrow ? bar.offsetHeight + (box.dataset.top === 'pin' ? tabBarHeight() : 0) + 56 : 142);
    top = Math.min(bottom - 110, head.offsetTop + head.offsetHeight + (narrow ? 34 : 40));
    line.width = narrow ? 2.6 : 3.2;
    line.r = narrow ? 7 : 8;
    line.size();
    scrub.style.top = `${top - 30}px`;
    scrub.style.bottom = `${H - bottom - 34}px`;
  };
  const view = (): LineView => {
    const { closes } = series!;
    const end = closes[closes.length - 1];
    const q = closes.slice(-n).map(v => (v / end - 1) * 100);
    const lo = Math.min(...q);
    const hi = Math.max(...q);
    const pad = (hi - lo) * 0.03 || 1;
    return { n: Math.min(n, closes.length), xl: -14, xd: W * (narrow ? 0.93 : 0.955), lo: lo - pad, hi: hi + pad, top, bot: bottom };
  };

  const frame = (dt: number) => {
    if (!W || !series || window.scrollY > box.offsetTop + H) return;
    if (intro < 1) {
      intro = Math.min(1, intro + dt / 1.15);
      line.head = ease.inOut(intro);
      if (intro >= 1) line.land();
    }
    if (next) {
      monthA = Math.max(0, monthA - dt * 7);
      if (!monthA) {
        line.months = next;
        next = null;
      }
    } else monthA = Math.min(1, monthA + dt * 4);
    line.monthA = monthA;
    line.monthY = bottom + (narrow ? 28 : 38);
    line.hot = intro < 1 ? -1 : key >= 0 ? key : hot !== null ? line.at(hot) : -1;
    line.frame(dt);
    const now = line.hot < 0 ? null : line.hot;
    if (now !== was) {
      was = now;
      onRead(now);
    }
  };
  const ink = () => {
    const before = intro;
    if (!before) intro = line.head = 1;
    frame(0);
    if (!before) {
      intro = 0;
      line.head = 0;
    }
  };
  const fit = () => {
    measure();
    if (!series) return;
    line.set(series.closes, view(), { melt: false });
    line.months = marksOf(series, n, narrow);
    next = null;
    ink();
  };

  const undo = new AbortController();
  const listen = { signal: undo.signal };
  const at = (event: PointerEvent) => {
    if (event.pointerType !== 'mouse' && event.type === 'pointermove' && !event.pressure) return;
    key = -1;
    hot = event.clientX;
  };
  const leave = () => {
    hot = null;
  };
  scrub.addEventListener('pointermove', at, listen);
  scrub.addEventListener('pointerdown', at, listen);
  scrub.addEventListener('pointerleave', leave, listen);
  scrub.addEventListener('pointercancel', leave, listen);
  scrub.addEventListener('pointerup', event => event.pointerType !== 'mouse' && leave(), listen);
  scrub.addEventListener(
    'keydown',
    event => {
      if (!series) return;
      const N = series.closes.length;
      const first = Math.max(0, N - n);
      if (event.key === 'Escape') {
        key = -1;
        return;
      }
      const by = { ArrowLeft: -1, ArrowRight: 1, PageUp: 5, PageDown: -5 }[event.key];
      if (!by && event.key !== 'Home' && event.key !== 'End') return;
      event.preventDefault();
      key = event.key === 'Home' ? first : event.key === 'End' ? N - 1 : clamp((key < 0 ? N - 1 : key) + by!, first, N - 1);
    },
    listen,
  );
  scrub.addEventListener('blur', () => (key = -1), listen);

  measure();
  line.head = still ? 1 : 0;
  const stop = loop(frame);
  const watch = new ResizeObserver(fit);
  watch.observe(box);
  let on = true;
  void document.fonts.ready.then(() => on && fit());

  return {
    /** Shows the last `count` points of a series. */
    show(wanted: Series, count: number) {
      const same = series === wanted;
      if (same && n === count) return;
      const had = series !== null;
      series = wanted;
      n = Math.min(count, wanted.closes.length);
      key = -1;
      hot = null;
      measure();
      if (same) line.view(view(), 0.75);
      else line.set(wanted.closes, view(), { melt: had, d: 0.75 });
      const marks = marksOf(wanted, n, narrow);
      if (had) next = marks;
      else {
        line.months = marks;
        ink();
      }
    },
    end() {
      on = false;
      stop();
      watch.disconnect();
      undo.abort();
    },
  };
}

export type Plot = ReturnType<typeof createPlot>;
