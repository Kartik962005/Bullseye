import { hueStyle, paintPage } from '@/lib/hues';
import { createLine, type LineLevel, type LineView } from '@/lib/line';
import { isSell, LOOK_BACK, type Call } from '@/lib/tonight';
import { clamp, damp, dayMonth, ease, isStill, lerp, loop, monthName, pct, tabBarHeight, weekday } from '@/lib/ui';

// The chart that fills the first screen. It starts as six months of one share
// and, as the page is scrolled, closes in on the last days, the plan, and one
// trade whose result you can drag. React draws the words; this moves the line,
// the labels on it and the dot.

export type HeroParts = {
  hero: HTMLElement;
  pin: HTMLElement;
  canvas: HTMLCanvasElement;
  fields: HTMLElement;
  msgs: HTMLElement[];
  grip: HTMLElement;
  bar: HTMLElement;
  who: HTMLElement;
  /** The reading beside the dot, the size of the move, the day the plan is for. */
  reading: HTMLElement;
  move: HTMLElement;
  day: HTMLElement;
  /** Stop, opening order, target, last close. */
  levels: HTMLElement[];
};

export type HeroEvents = {
  /** Another share was chosen, by a press or by itself. */
  picked: (index: number) => void;
  /** The price the dot stands at has changed. `quick` follows a finger. */
  priced: (price: number, quick: boolean) => void;
  /** The day being read. */
  read: (close: number, label: string) => void;
};

/** Sessions in view at each step, and how far across the last close sits. */
const LOOK = [{ n: 120, x: 0.785 }, { n: 27, x: 0.7 }, { n: 9, x: 0.4 }, { n: 5, x: 0.3 }];
const LOOK_NARROW = [{ n: 84, x: 0.6 }, { n: 25, x: 0.6 }, { n: 8, x: 0.34 }, { n: 4, x: 0.24 }];
const INTRO = 1.7;

/** The price that ends the trade well: the target, or the far end of the likely range. */
export const goalOf = (call: Call) => call.target ?? (isSell(call) ? call.low : call.high);

export function createHero(parts: HeroParts, calls: Call[], events: HeroEvents, start: number) {
  const { hero, pin, canvas, fields, msgs, grip, bar, who, reading, move, day, levels } = parts;
  const still = isStill();
  const line = createLine(canvas);
  let k = start;
  let H = 0;
  let W = 0;
  let narrow = false;
  let low = false;
  let up = false;
  let side = 0;
  let gutter = 0;
  let bottom = 0;
  let tops: number[] = [];
  let t = 0;
  let step = -1;
  let price = calls[k].close;
  let drag: number | null = null;
  let demo: { legs: Array<[from: number, to: number, seconds: number, pause: number]>; i: number; t: number } | null = null;
  let mine = false; // the reader has moved the dot
  let touched = false; // the reader has chosen a share or read the line
  let hotX: number | null = null;
  let read = -1;
  let intro = still ? 1 : 0;
  let landed = still;
  let readingA = 1;
  let rx: number | null = null;
  let ry = 0;
  let ready = false;

  const lines: LineLevel[] = [0, 1, 2, 3].map(i => ({ p: 0, a: 0, x0: 0, x1: 0, w: 1.8, dash: i % 2 ? [2, 7] : undefined }));
  const percent = (c: Call, v: number) => (v / c.close - 1) * 100;
  const heights = (c: Call) => [c.stop, c.sellAt ?? c.close, goalOf(c), c.close].map(v => percent(c, v));
  const bounds = (c: Call) => [Math.min(goalOf(c), c.stop), Math.max(goalOf(c), c.stop)] as const;
  const backTo = (c: Call) => Math.max(0, c.closes.length - 1 - LOOK_BACK);

  const views = (c: Call): LineView[] => {
    const N = c.closes.length;
    return (narrow || low ? LOOK_NARROW : LOOK).map(({ n, x }, j) => {
      const near = c.closes.slice(Math.max(0, N - n)).map(v => percent(c, v));
      if (j > 1) near.push(...bounds(c).map(v => percent(c, v)));
      const lo = Math.min(...near);
      const hi = Math.max(...near);
      const pad = (hi - lo || 1) * (j > 1 ? 0.07 : 0.02);
      return { n, xd: side + x * (W - side), xl: low ? side + 30 : -14, lo: lo - pad, hi: hi + pad, top: tops[j], bot: bottom };
    });
  };
  const viewAt = (c: Call, at: number): LineView => {
    const all = views(c);
    const i = Math.min(2, Math.floor(at));
    const u = at - i;
    const [a, b] = [all[i], all[i + 1]];
    const mix = (key: keyof LineView) => lerp(a[key], b[key], u);
    return { n: Math.exp(lerp(Math.log(a.n), Math.log(b.n), u)), xd: mix('xd'), xl: mix('xl'), lo: mix('lo'), hi: mix('hi'), top: mix('top'), bot: mix('bot') };
  };

  const measure = () => {
    W = document.documentElement.clientWidth;
    H = pin.offsetHeight;
    narrow = W <= 860;
    low = W >= 560 && H < (narrow ? 640 : 540);
    up = narrow && !low;
    side = low ? Math.round(W * 0.47) : 0;
    gutter = msgs[0].offsetLeft;
    bottom = H - (narrow ? bar.offsetHeight + tabBarHeight() + (low ? 50 : 58) : low ? 132 : 154);
    tops = msgs.map((m, j) =>
      low ? (narrow ? 74 : 100) : Math.min(bottom - (j && H >= 540 ? 120 : 60), Math.max(narrow ? 0 : H * 0.455, m.offsetTop + m.offsetHeight + (narrow ? 48 : 46))),
    );
    line.width = narrow ? 2.6 : 3.2;
    line.r = narrow ? 7 : 8;
    line.up = up;
    line.aside = !up;
    line.left = low ? side + 14 : 26;
    line.size();
  };
  const monthsOf = (c: Call) => {
    const out: Array<[number, string]> = [];
    let before = '';
    c.dates.forEach((date, i) => {
      const month = date.slice(0, 7);
      if (month === before) return;
      if (before) out.push([i, monthName(date)]);
      before = month;
    });
    return out;
  };

  // ── The price of the dot ──────────────────────────────────────────────────
  const set = (to: number, quick = false) => {
    const c = calls[k];
    const [least, most] = bounds(c);
    price = clamp(to, least, most);
    grip.setAttribute('aria-valuemin', least.toFixed(2));
    grip.setAttribute('aria-valuemax', most.toFixed(2));
    grip.setAttribute('aria-valuenow', price.toFixed(2));
    events.priced(price, quick);
  };
  /** First the good end, then the stop, so both are seen. Then it is yours. */
  const play = () => {
    const c = calls[k];
    const goal = goalOf(c);
    if (mine || still) {
      if (!mine) set(goal);
      return;
    }
    demo = {
      legs: [
        [c.close, goal, 1.1, 1.5],
        [goal, c.stop, 1.5, 1.7],
        [c.stop, lerp(c.close, goal, 0.55), 1.1, 0],
      ],
      i: 0,
      t: -0.35,
    };
  };

  // ── Changing the share: its colour opens out of the dot, the line bends into its line ──
  const mark = () =>
    who.querySelectorAll<HTMLElement>('[role=radio]').forEach((button, i) => {
      button.setAttribute('aria-checked', String(i === k));
      button.tabIndex = i === k ? 0 : -1;
    });
  const calm = () => {
    touched = true;
    who.classList.remove('auto');
  };
  const pick = (next: number, byHand = false) => {
    if (byHand) calm();
    if (next === k && ready) return;
    k = next;
    const c = calls[k];
    const field = document.createElement('div');
    field.className = 'f';
    for (const [name, value] of Object.entries(hueStyle(c.hue))) field.style.setProperty(name, String(value));
    const { x, y } = line.dot;
    const reach = Math.hypot(Math.max(x, W - x), Math.max(y, H - y));
    fields.append(field);
    const settle = () => {
      while (field.previousSibling) field.previousSibling.remove();
    };
    if (still) settle();
    else
      field.animate([{ clipPath: `circle(${line.r}px at ${x}px ${y}px)` }, { clipPath: `circle(${reach}px at ${x}px ${y}px)` }], {
        duration: 900,
        easing: 'cubic-bezier(.6,0,.15,1)',
      }).onfinish = settle;
    paintPage(c.hue);
    line.set(c.closes, viewAt(c, t), { melt: ready, d: 1 });
    line.months = monthsOf(c);
    read = -1;
    demo = null;
    price = c.close;
    events.picked(k);
    set(c.close);
    mark();
    if (step === 3) play();
  };

  // ── Placing the words on the chart ────────────────────────────────────────
  const put = (el: HTMLElement, x: number, y: number, a: number) => {
    el.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;
    el.style.opacity = a.toFixed(3);
    el.style.visibility = a < 0.01 ? 'hidden' : '';
  };

  const frame = (dt: number) => {
    if (!W) return;
    const y = window.scrollY;
    const span = hero.offsetHeight - H;
    if (y > hero.offsetHeight + 20) return;
    const c = calls[k];
    const s = clamp(span > 0 ? y / span : 0) * 3;
    const i0 = Math.min(2, Math.floor(s));
    t = still ? Math.round(s) : i0 + ease.inOut(clamp((s - i0 - 0.2) / 0.6));
    const now = Math.round(t);
    if (now !== step) {
      step = now;
      msgs.forEach((m, i) => {
        m.classList.toggle('on', i === step);
        m.classList.toggle('past', i < step);
        m.inert = i !== step;
      });
      grip.tabIndex = step === 3 ? 0 : -1;
      grip.classList.toggle('live', step === 3);
      if (step === 3) play();
      else {
        demo = null;
        if (!mine) price = c.close;
      }
    }
    who.classList.toggle('hold', t > 0.1 || hotX !== null);
    who.classList.toggle('intro', intro < 1);
    if (demo) {
      demo.t += dt;
      const [from, to, seconds, pause] = demo.legs[demo.i];
      if (demo.t >= 0) set(lerp(from, to, ease.inOut(clamp(demo.t / seconds))));
      if (demo.t > seconds + pause) {
        demo.t = 0;
        demo.i += 1;
        if (demo.i >= demo.legs.length) demo = null;
      }
    }

    line.view(viewAt(c, t));
    if (intro < 1) {
      intro = Math.min(1, intro + dt / INTRO);
      line.head = ease.inOut(clamp((intro - 0.06) / 0.94));
      if (intro >= 1 && !landed) {
        landed = true;
        line.land();
        if (!touched && calls.length > 1) who.classList.add('auto');
      }
    }
    line.monthA = clamp(1 - t * 2.4);
    line.monthY = bottom + (narrow ? 38 : 50);
    line.edge = W - gutter;
    line.hot = hotX !== null && t < 1.3 && intro >= 1 ? line.at(hotX) : -1;
    line.from = backTo(c);
    line.fromA = clamp((t - 0.4) / 0.5) * clamp(1 - (t - 1.15) / 0.4);
    line.gap = { i: line.from, a: clamp((t - 0.62) / 0.38) * clamp(1 - (t - 1.1) / 0.28) * (line.hot < 0 ? 1 : 0) };

    const P = heights(c);
    const A = [
      clamp((t - 1.5) / 0.4),
      c.sellAt ? clamp((t - 1.6) / 0.4) * clamp(1 - (t - 2.1) / 0.35) : 0,
      clamp((t - 1.7) / 0.3),
      clamp((t - 2.35) / 0.4),
    ];
    lines.forEach((v, i) => {
      v.p = A[i] < 0.02 ? P[i] : damp(v.p, P[i], 10, dt);
      v.a = A[i];
      v.x0 = line.last.x + (i === 3 ? 12 : 30);
      v.x1 = W - gutter;
    });
    line.levels = lines;
    line.go = still ? (t > 2.5 ? 1 : 0) : ease.inOut(clamp((t - 2.3) / 0.6));
    line.gx = lerp(line.last.x, W - gutter, narrow ? 0.5 : 0.46);
    line.gp = percent(c, price);
    line.shade = line.go > 0 ? { x0: line.last.x, x1: line.gx, p0: 0, p1: line.gp, a: line.go, win: isSell(c) ? price < c.close : price > c.close } : null;
    line.frame(dt);

    // The reading walks with the dot; while a day is read it stands under the chart
    const running = intro < 1;
    const off = running && (up || intro < 0.12);
    const wanted = clamp(1 - (t - 1.12) / 0.25);
    const hot = line.hot;
    const foot = hot >= 0 || running;
    readingA = off ? 0 : damp(readingA, wanted, 14, dt);
    reading.classList.toggle('hot', foot);
    const rw = reading.offsetWidth;
    let tx: number;
    let ty: number;
    if (foot) {
      tx = clamp(line.dot.x - rw / 2, Math.max(gutter, side), W - gutter - rw);
      ty = up ? line.V.top - 33 : bottom + (narrow ? 17 : 29);
      line.mid = up || off ? -999 : tx + rw / 2;
    } else {
      tx = Math.min(line.dot.x + (narrow ? 18 : 34), W - rw - 14);
      ty = line.dot.y - 27;
      line.mid = -999;
    }
    if (rx === null || running) [rx, ry] = [tx, ty];
    else [rx, ry] = [damp(rx, tx, 26, dt), damp(ry, ty, 26, dt)];
    put(reading, rx, ry, Math.min(readingA, wanted));
    const at = hot >= 0 ? hot : running ? Math.round(lerp(Math.max(0, line.N - line.V.n), line.N - 1, line.head)) : line.N - 1;
    if (at !== read) {
      read = at;
      const date = c.dates[at];
      events.read(c.closes[at], at === line.N - 1 ? `${weekday(date)}’s close` : `${weekday(date).slice(0, 3)} ${dayMonth(date)}`);
    }

    const gap = line.gap;
    if (gap.a > 0 && line.q) {
      const y0 = line.y(line.q[line.from]);
      const y1 = line.y(0);
      const roomy = Math.abs(y1 - y0) > (narrow ? 96 : 116);
      put(move, line.last.x + (roomy ? 14 : -move.offsetWidth / 2), roomy ? (y0 + y1 - 44) / 2 - 15 : Math.min(y0, y1) - (narrow ? 38 : 46), gap.a);
    } else put(move, 0, 0, 0);
    levels.forEach((el, i) => {
      // The lowest line carries its words below it, the others above.
      const under = i < 3 && P[i] === Math.min(P[0], P[2]);
      put(el, W - gutter - el.offsetWidth, line.y(lines[i].p) + (under ? 8 : -31), A[i]);
    });
    put(day, line.last.x + 30, bottom + (narrow ? 25 : 30), clamp((t - 1.6) / 0.4));
    grip.style.transform = `translate(${line.dot.x}px,${line.dot.y}px)`;
  };

  /**
   * Draws the chart at once, finished if its entrance has not begun, so a page
   * that is not on screen yet, or is being resized, is never empty.
   */
  const ink = () => {
    const before = intro;
    if (!before) intro = line.head = 1;
    frame(0);
    if (!before) {
      intro = 0;
      line.head = 0;
    }
  };
  const refit = () => {
    measure();
    if (!ready) return;
    line.set(calls[k].closes, viewAt(calls[k], t), { melt: false });
    ink();
  };

  // ── Reading the line, dragging the dot, choosing a share ──────────────────
  const undo = new AbortController();
  const listen = { signal: undo.signal };
  const inPin = (event: PointerEvent) => event.clientY - pin.getBoundingClientRect().top;
  pin.addEventListener(
    'pointermove',
    event => {
      if (drag !== null) return;
      const y = inPin(event);
      const outside = t > 1.2 || y < line.V.top - 50 || y > line.V.bot + 26 || event.clientX < side - 14;
      if (outside || (event.pointerType !== 'mouse' && !event.pressure) || (event.target as Element).closest('button, a')) {
        hotX = null;
        return;
      }
      hotX = event.clientX;
      if (!touched) calm();
    },
    listen,
  );
  const leave = () => {
    hotX = null;
  };
  pin.addEventListener('pointerleave', leave, listen);
  pin.addEventListener('pointercancel', leave, listen);
  pin.addEventListener('pointerup', event => event.pointerType !== 'mouse' && leave(), listen);

  grip.addEventListener(
    'pointerdown',
    event => {
      grip.setPointerCapture(event.pointerId);
      demo = null;
      mine = true;
      drag = inPin(event) - line.dot.y;
    },
    listen,
  );
  grip.addEventListener(
    'pointermove',
    event => {
      if (drag === null) return;
      const { top, bot, lo, hi } = line.V;
      const p = hi - ((inPin(event) - drag - top) / (bot - top)) * (hi - lo);
      set(calls[k].close * (1 + p / 100), true);
    },
    listen,
  );
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture'] as const) grip.addEventListener(name, () => (drag = null), listen);
  grip.addEventListener(
    'keydown',
    event => {
      const [least, most] = bounds(calls[k]);
      const size = (most - least) / 40;
      const by = { ArrowUp: size, ArrowRight: size, ArrowDown: -size, ArrowLeft: -size, PageUp: size * 5, PageDown: -size * 5 }[event.key];
      const to = event.key === 'Home' ? least : event.key === 'End' ? most : by ? price + by : null;
      if (to === null) return;
      event.preventDefault();
      demo = null;
      mine = true;
      set(to);
    },
    listen,
  );
  who.addEventListener(
    'click',
    event => {
      const button = (event.target as Element).closest<HTMLElement>('[role=radio]');
      if (button) pick(Number(button.dataset.k), true);
    },
    listen,
  );
  who.addEventListener(
    'keydown',
    event => {
      const by = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (!by) return;
      event.preventDefault();
      pick((k + by + calls.length) % calls.length, true);
      who.querySelectorAll<HTMLElement>('[role=radio]')[k].focus();
    },
    listen,
  );
  who.addEventListener('animationend', event => event.animationName === 'fillup' && !touched && pick((k + 1) % calls.length), listen);

  // ── Start ─────────────────────────────────────────────────────────────────
  const first = calls[k];
  line.N = first.closes.length;
  line.close = first.close;
  measure();
  line.set(first.closes, viewAt(first, 0), { melt: false });
  line.months = monthsOf(first);
  line.head = still ? 1 : 0;
  heights(first).forEach((p, i) => (lines[i].p = p));
  paintPage(first.hue);
  mark();
  set(first.close);
  ready = true;
  ink();
  const stop = loop(frame);
  const watch = new ResizeObserver(refit);
  watch.observe(pin);
  let on = true;
  void document.fonts.ready.then(() => on && refit());

  return {
    line,
    /** The word for the day ahead, at the right end of the months. */
    ahead(text: string) {
      line.ahead = text;
    },
    refit,
    /** Where the page has to be scrolled to for the second screen. */
    why: () => hero.offsetTop + (hero.offsetHeight - H) / 3,
    end() {
      on = false;
      stop();
      watch.disconnect();
      undo.abort();
      who.classList.remove('auto', 'intro', 'hold');
      while (fields.children.length > 1) fields.lastChild!.remove();
    },
  };
}

export type HeroChart = ReturnType<typeof createHero>;

/** "+4.2%" for the move that is talked about. */
export const moveText = (call: Call) => {
  const then = call.closes[Math.max(0, call.closes.length - 1 - LOOK_BACK)];
  return pct((call.close / then - 1) * 100, 1);
};
