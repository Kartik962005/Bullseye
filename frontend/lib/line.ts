import { clamp, ease, isStill, lerp } from './ui';

// The one chart of the site: a price line that ends in a dot, drawn on a field
// of colour. Prices are kept as percent away from the last close, so one share
// can turn into another.

export type LineView = {
  /** Sessions in view, and where the first and the last of them sit. */
  n: number;
  xl: number;
  xd: number;
  /** Percent range, and the pixels it is drawn between. */
  lo: number;
  hi: number;
  top: number;
  bot: number;
};
export type LineLevel = { p: number; a: number; x0: number; x1: number; w?: number; dash?: number[] };
export type LineShade = { x0: number; x1: number; p0: number; p1: number; a: number; win: boolean };

const MELTED = ['n', 'lo', 'hi'] as const;

export function createLine(canvas: HTMLCanvasElement) {
  const g = canvas.getContext('2d')!;
  const still = isStill();
  let font = 'sans-serif';
  let target: Float32Array | null = null;
  let targetView: LineView | null = null;
  let oldLine: Float32Array | null = null;
  const oldView = { n: 0, lo: 0, hi: 0 };
  let left = 0;
  let leftTime = 0;
  let duration = 0.9;
  let pulse = 0;
  let landing = -1;

  const line = {
    W: 0,
    H: 0,
    N: 0,
    close: 0,
    q: null as Float32Array | null,
    V: { n: 120, xl: 0, xd: 0, lo: -1, hi: 1, top: 0, bot: 1 } as LineView,
    /** How much of the line is drawn, 0 to 1. */
    head: 1,
    /** The day being read, or -1. */
    hot: -1,
    /** The part being talked about starts here; `fromA` is how far the rest steps back. */
    from: -1,
    fromA: 0,
    months: [] as Array<[number, string]>,
    monthA: 1,
    monthY: 0,
    levels: [] as LineLevel[],
    shade: null as LineShade | null,
    gap: null as { i: number; a: number } | null,
    dot: { x: 0, y: 0 },
    last: { x: 0, y: 0 },
    ink: '#fff',
    width: 3.2,
    r: 8,
    /** Layout hints set by the page: narrow screens, a label under the chart, the right edge. */
    left: 26,
    mid: -999,
    up: false,
    aside: false,
    ahead: '',
    edge: 0,
    /** The dot leaving the line: progress, x and price. */
    go: 0,
    gx: 0,
    gp: 0,

    size() {
      const d = Math.min(2, window.devicePixelRatio || 1);
      line.W = canvas.clientWidth;
      line.H = canvas.clientHeight;
      canvas.width = Math.round(line.W * d);
      canvas.height = Math.round(line.H * d);
      g.setTransform(d, 0, 0, d, 0, 0);
      font = getComputedStyle(canvas).fontFamily || font;
    },

    /** Whatever was on screen melts into the new line; `left` is how much of the old picture remains. */
    set(closes: number[], view: LineView, { melt = true, d = 0.9 } = {}) {
      const close = closes[closes.length - 1];
      const next = Float32Array.from(closes, v => (v / close - 1) * 100);
      const now = line.q;
      if (melt && now && !still) {
        // Lines of different lengths are matched from their last day backwards.
        const shift = next.length - now.length;
        oldLine = Float32Array.from(next, (v, i) => now[Math.max(0, i - shift)] - v);
        for (const k of MELTED) oldView[k] = line.V[k] - view[k];
        left = 1;
        leftTime = 0;
        duration = d;
      } else {
        oldLine = null;
        left = 0;
      }
      target = next;
      targetView = { ...view };
      line.N = next.length;
      line.close = close;
      line.q = Float32Array.from(next);
      if (!oldLine) line.V = { ...view };
      else for (let i = 0; i < next.length; i++) line.q[i] = next[i] + oldLine[i];
    },

    /** A view that follows the scroll is taken as it is; one that was asked for with a tap glides. */
    view(v: LineView, seconds = 0) {
      if (seconds && !still && line.q && target) {
        const q = line.q;
        const to = target;
        oldLine = Float32Array.from(to, (x, i) => q[i] - x);
        for (const k of MELTED) oldView[k] = line.V[k] - v[k];
        left = 1;
        leftTime = 0;
        duration = seconds;
      }
      targetView = { ...v };
    },

    x: (i: number) => line.V.xd - ((line.N - 1 - i) * (line.V.xd - line.V.xl)) / (line.V.n - 1),
    y: (p: number) => line.V.top + ((line.V.hi - p) / (line.V.hi - line.V.lo)) * (line.V.bot - line.V.top),
    at: (x: number) =>
      clamp(
        Math.round(line.N - 1 - (line.V.xd - x) / ((line.V.xd - line.V.xl) / (line.V.n - 1))),
        Math.max(0, Math.ceil(line.N - line.V.n)),
        line.N - 1,
      ),
    val(f: number) {
      const a = Math.floor(f);
      return lerp(line.q![a], line.q![Math.min(line.N - 1, a + 1)], f - a);
    },
    land() {
      landing = 0;
    },

    frame(dt: number) {
      if (!target || !targetView || !line.q || !line.W) return;
      if (left > 0) {
        leftTime += dt;
        left = leftTime >= duration ? 0 : 1 - ease.out(clamp(leftTime / duration));
      }
      line.V = { ...targetView };
      if (left && oldLine) {
        for (const k of MELTED) line.V[k] += oldView[k] * left;
        for (let i = 0; i < line.N; i++) line.q[i] = target[i] + oldLine[i] * left;
      } else line.q.set(target);

      const { W, H, V, N, q } = line;
      const X = line.x;
      const Y = line.y;
      const first = Math.max(0, N - 1 - (V.xd + 30 - V.xl) / ((V.xd - V.xl) / (V.n - 1)));
      const run = (a: number, b: number) => {
        g.beginPath();
        g.moveTo(X(a), Y(line.val(a)));
        for (let i = Math.floor(a) + 1; i <= b; i++) g.lineTo(X(i), Y(q[i]));
        if (b % 1) g.lineTo(X(b), Y(line.val(b)));
        g.stroke();
      };
      g.clearRect(0, 0, W, H);
      g.lineJoin = g.lineCap = 'round';
      g.strokeStyle = g.fillStyle = line.ink;

      // Months or days under the line
      if (line.monthA > 0.01) {
        g.font = `400 15px ${font}`;
        g.textAlign = 'center';
        const room = (x: number) => 0.74 * line.monthA * clamp((Math.abs(x - line.mid) - 92) / 60);
        for (const [i, text] of line.months) {
          const x = X(i);
          g.globalAlpha = room(x);
          if (x > line.left && x < W - 26) g.fillText(text, x, line.monthY);
        }
        if (line.ahead) {
          g.globalAlpha = room(line.edge - 34);
          g.textAlign = 'right';
          g.fillText(line.ahead, line.edge, line.monthY);
        }
      }

      // What is won or lost, as a lighter or darker block
      if (line.shade && line.shade.a > 0.01) {
        const { x0, x1, p0, p1, a, win } = line.shade;
        g.globalAlpha = a * (win ? 0.15 : 0.24);
        g.fillStyle = win ? '#fff' : '#000';
        g.fillRect(x0, Math.min(Y(p0), Y(p1)), x1 - x0, Math.abs(Y(p0) - Y(p1)));
        g.fillStyle = line.ink;
      }
      for (const v of line.levels) {
        if (v.a <= 0.01) continue;
        g.globalAlpha = v.a;
        g.lineWidth = v.w ?? 1.6;
        g.setLineDash(v.dash ?? []);
        g.beginPath();
        g.moveTo(v.x0, Y(v.p));
        g.lineTo(lerp(v.x0, v.x1, ease.out3(v.a)), Y(v.p));
        g.stroke();
      }
      g.setLineDash([]);

      // The move being talked about
      if (line.gap && line.gap.a > 0.01) {
        const { i, a } = line.gap;
        const x = X(N - 1);
        const y0 = Y(q[i]);
        const y1 = Y(0);
        g.globalAlpha = 0.7 * a;
        g.lineWidth = 1.5;
        g.setLineDash([2, 7]);
        g.beginPath();
        g.moveTo(X(i), y0);
        g.lineTo(lerp(X(i), x, ease.out3(a)), y0);
        g.stroke();
        g.setLineDash([]);
        g.globalAlpha = a;
        g.beginPath();
        g.moveTo(x, y0);
        g.lineTo(x, lerp(y0, y1, ease.out3(a)));
        g.stroke();
        g.beginPath();
        g.arc(X(i), y0, 5, 0, 7);
        g.fill();
      }

      // The line
      g.lineWidth = line.width;
      const end = lerp(first, N - 1, line.head);
      if (line.hot >= 0) {
        g.globalAlpha = 1;
        run(first, Math.max(first, line.hot));
        g.globalAlpha = 0.34;
        if (line.hot < N - 1) run(line.hot, N - 1);
      } else if (line.fromA > 0.01 && line.from > first) {
        g.globalAlpha = lerp(1, 0.42, line.fromA);
        run(first, line.from);
        g.globalAlpha = 1;
        run(line.from, N - 1);
      } else {
        g.globalAlpha = 1;
        if (end > first) run(first, end);
        if (end < N - 1) {
          g.globalAlpha = 0.34;
          run(Math.max(first, end), N - 1);
        }
      }

      // The dot
      line.last.x = X(N - 1);
      line.last.y = Y(q[N - 1]);
      let dx: number;
      let dy: number;
      if (line.hot >= 0) {
        dx = X(line.hot);
        dy = Y(q[Math.round(line.hot)]);
      } else if (line.go > 0) {
        dx = lerp(line.last.x, line.gx, line.go);
        dy = lerp(line.last.y, Y(line.gp), line.go);
        g.globalAlpha = 0.85 * line.go;
        g.lineWidth = 2.4;
        g.setLineDash([0.1, 9]);
        g.beginPath();
        g.moveTo(line.last.x, line.last.y);
        g.lineTo(dx, dy);
        g.stroke();
        g.setLineDash([]);
        g.globalAlpha = 1;
        g.beginPath();
        g.arc(line.last.x, line.last.y, 4.5, 0, 7);
        g.fill();
      } else {
        dx = X(end);
        dy = Y(line.val(end));
      }
      line.dot.x = dx;
      line.dot.y = dy;
      if (line.hot >= 0) {
        g.globalAlpha = 0.4;
        g.lineWidth = 1.2;
        g.beginPath();
        g.moveTo(dx, V.top - (line.up ? 4 : 26));
        g.lineTo(dx, V.bot + (line.up ? 14 : line.aside ? 22 : 4));
        g.stroke();
      }
      const ring = (radius: number, alpha: number, width: number) => {
        g.globalAlpha = alpha;
        g.lineWidth = width;
        g.beginPath();
        g.arc(dx, dy, radius, 0, 7);
        g.stroke();
      };
      if (landing >= 0) {
        landing += dt;
        const p = clamp(landing / 1.1);
        if (p < 1) {
          for (const [delay, radius] of [[0, 74], [0.16, 48]]) {
            const u = clamp((p - delay) / (1 - delay));
            if (u > 0) ring(line.r + (radius - line.r) * ease.out3(u), 0.6 * Math.pow(1 - u, 1.6), 1.8);
          }
        } else landing = -1;
      }
      if (!still && line.head >= 1 && line.hot < 0) {
        pulse = (pulse + dt / 3) % 1;
        const u = clamp(pulse / 0.6);
        ring(line.r + 22 * ease.out3(u), 0.5 * (1 - u), 1.5);
      }
      g.globalAlpha = 1;
      g.beginPath();
      g.arc(dx, dy, line.r, 0, 7);
      g.fill();
    },
  };
  return line;
}

export type Line = ReturnType<typeof createLine>;
