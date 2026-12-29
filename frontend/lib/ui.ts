// Small helpers shared by every page: easing, number and date wording, scrolling.
// Pure where possible, so server components can use the wording too.

export const clamp = (v: number, a = 0, b = 1) => (v < a ? a : v > b ? b : v);
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
/** Smoothing that moves the same distance per second on 60 and 144 Hz screens. */
export const damp = (a: number, b: number, k: number, dt: number) => lerp(a, b, 1 - Math.exp(-k * dt));

export const ease = {
  out: (t: number) => 1 - Math.pow(1 - t, 4),
  out3: (t: number) => 1 - Math.pow(1 - t, 3),
  inOut: (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
};
export const EASE_OUT = 'cubic-bezier(.22,1,.36,1)';

// ── Numbers ─────────────────────────────────────────────────────────────────

const has = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** 1234.5 → "1,234.50", grouped the Indian way. */
export const inr = (v: number, digits = 2) =>
  Number(v).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
/** A whole-rupee amount: "₹1,240". */
export const rupees = (v: number) => `₹${inr(Math.round(v), 0)}`;
/** "+1.20%" or "−1.20%", with a true minus sign and no sign on zero. */
export const pct = (v: number, digits = 2) => {
  const size = Math.abs(v).toFixed(digits);
  return `${Number(size) === 0 ? '' : v > 0 ? '+' : '−'}${size}%`;
};
/** Rupees in crore, rounded for reading: "₹16.7 lakh crore", "₹8,420 crore". */
export const crore = (v: number) =>
  v >= 100000 ? `₹${(v / 100000).toLocaleString('en-IN', { maximumFractionDigits: 1 })} lakh crore` : `₹${inr(v, 0)} crore`;

/** Prices in the share's own currency. US shares group in thousands. */
export const priceText = (v: number, currency = '₹') =>
  currency === '₹'
    ? inr(v)
    : `${currency}${Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/**
 * A price that the exchange takes in an order: whole steps, coarser for dearer
 * shares. The evening email rounds the same way (order_price in the backend).
 */
export function orderPrice(price: number) {
  const step = price < 1000 ? 0.05 : price < 5000 ? 0.1 : price < 10000 ? 0.5 : price < 20000 ? 1 : 5;
  return Number((Math.round(price / step) * step).toFixed(2));
}

// ── Dates (all ISO days, read as UTC so they never shift) ───────────────────

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const FULL_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

const parts = (iso: string) => iso.slice(0, 10).split('-').map(Number) as [number, number, number];
export const monthName = (iso: string) => MONTHS[parts(iso)[1] - 1];
/** "24 Dec", or "24 Dec 2026" with the year. */
export const dayMonth = (iso: string, year = false) => {
  const [y, m, d] = parts(iso);
  return `${d} ${MONTHS[m - 1]}${year ? ` ${y}` : ''}`;
};
/** "24 December" */
export const longDay = (iso: string) => {
  const [, m, d] = parts(iso);
  return `${d} ${FULL_MONTHS[m - 1]}`;
};
export const weekday = (iso: string) => DAYS[new Date(`${iso.slice(0, 10)}T00:00:00Z`).getUTCDay()];

const daysApart = (from: string, to: string) =>
  Math.round((Date.parse(`${to.slice(0, 10)}T00:00:00Z`) - Date.parse(`${from.slice(0, 10)}T00:00:00Z`)) / 86400000);

/** How a session is spoken of from `today`: "today", "tomorrow", "on Monday" or "on 4 January". */
export const whenIs = (day: string, today: string) => {
  const gap = daysApart(today, day);
  if (gap === 0) return 'today';
  if (gap === 1) return 'tomorrow';
  if (gap === -1) return 'yesterday';
  return gap > 1 && gap < 7 ? `on ${weekday(day)}` : `on ${longDay(day)}`;
};

// ── In the browser ──────────────────────────────────────────────────────────

/** True when the system asks for less motion. */
export const isStill = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Height of the bar at the bottom of a phone, 0 elsewhere. */
export const tabBarHeight = () => {
  const bar = document.querySelector<HTMLElement>('.tabs');
  return bar && getComputedStyle(bar).display !== 'none' ? bar.offsetHeight : 0;
};

/** Scrolls at a calm pace. A wheel, a touch or a key takes over at once. */
export function glide(to: number, ms = 1500) {
  if (isStill()) {
    window.scrollTo({ top: to, behavior: 'instant' });
    return;
  }
  const from = window.scrollY;
  const start = performance.now();
  const events = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const;
  let on = true;
  const stop = () => {
    on = false;
    events.forEach(name => window.removeEventListener(name, stop));
  };
  events.forEach(name => window.addEventListener(name, stop, { passive: true }));
  const step = (time: number) => {
    if (!on) return;
    const p = clamp((time - start) / ms);
    window.scrollTo({ top: lerp(from, to, 0.5 - Math.cos(Math.PI * p) / 2), behavior: 'instant' });
    if (p < 1) requestAnimationFrame(step);
    else stop();
  };
  requestAnimationFrame(step);
}

/** Runs fn(dt) every frame while the page is visible. Returns the function that stops it. */
export function loop(fn: (dt: number) => void) {
  let last = 0;
  let id = 0;
  const frame = (time: number) => {
    id = requestAnimationFrame(frame);
    const dt = Math.min(0.05, last ? (time - last) / 1000 : 0.016);
    last = time;
    fn(dt);
  };
  const visible = () => {
    cancelAnimationFrame(id);
    if (!document.hidden) {
      last = 0;
      id = requestAnimationFrame(frame);
    }
  };
  id = requestAnimationFrame(frame);
  document.addEventListener('visibilitychange', visible);
  return () => {
    cancelAnimationFrame(id);
    document.removeEventListener('visibilitychange', visible);
  };
}

export { has as isNumber };
