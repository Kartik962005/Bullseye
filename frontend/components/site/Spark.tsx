/** A small price line that ends in a dot. */
export function Spark({ closes, width = 132, height = 40, dot = true }: { closes: number[]; width?: number; height?: number; dot?: boolean }) {
  if (closes.length < 2) return null;
  const low = Math.min(...closes);
  const high = Math.max(...closes);
  const range = high - low || 1;
  const x = (i: number) => 2 + (i / (closes.length - 1)) * (width - (dot ? 10 : 4));
  const y = (v: number) => 4 + ((high - v) / range) * (height - 8);
  const path = closes.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('');
  const end = closes.length - 1;
  return (
    <svg className="sk" viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden="true">
      <path pathLength={1} d={path} />
      {dot && <circle cx={x(end).toFixed(1)} cy={y(closes[end]).toFixed(1)} r="3" />}
    </svg>
  );
}
