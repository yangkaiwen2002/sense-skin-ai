export interface PricePoint {
  time: string;
  price: number | null;
  volume?: number | null;
}
export function chartModel(input: PricePoint[], gapMs = 36 * 3600_000) {
  const unique = new Map<number, PricePoint>();
  for (const p of input) {
    const time = Date.parse(p.time);
    if (Number.isFinite(time)) unique.set(time, p);
  }
  const ordered = [...unique].sort((a, b) => a[0] - b[0]);
  const points = ordered
    .filter(
      ([, p]) =>
        typeof p.price === "number" && Number.isFinite(p.price) && p.price > 0,
    )
    .map(([time, p]) => ({ ...p, timestamp: time, price: p.price as number }));
  const prices = points.map((p) => p.price),
    low = prices.length ? Math.min(...prices) : null,
    high = prices.length ? Math.max(...prices) : null;
  const start = points[0],
    end = points.at(-1);
  const delta = points.length > 1 ? end!.price - start.price : null;
  const span = start && end ? end.timestamp - start.timestamp : 0;
  const pad =
    low !== null && high !== null
      ? Math.max((high - low) * 0.12, high * 0.005, 0.01)
      : 1;
  const x = (stamp: number) =>
    span ? 24 + ((stamp - start.timestamp) / span) * 852 : 450;
  const y = (value: number) =>
    254 -
    ((value - (low ?? 0) + pad) / ((high ?? 0) - (low ?? 0) + 2 * pad)) * 220;
  const segments: string[] = [];
  let current = "",
    previous: number | null = null;
  for (const [time, p] of ordered) {
    if (
      typeof p.price !== "number" ||
      !Number.isFinite(p.price) ||
      p.price <= 0
    ) {
      if (current) segments.push(current);
      current = "";
      previous = null;
      continue;
    }
    if (previous !== null && time - previous > gapMs) {
      if (current) segments.push(current);
      current = "";
    }
    current += `${current ? " L" : "M"}${x(time).toFixed(2)},${y(p.price).toFixed(2)}`;
    previous = time;
  }
  if (current) segments.push(current);
  return {
    points,
    low,
    high,
    start,
    end,
    delta,
    percent: delta !== null ? (delta / start.price) * 100 : null,
    x,
    y,
    segments,
  };
}
export function nearestPoint(points: { timestamp: number }[], ratio: number) {
  if (points.length <= 1) return 0;
  const stamp =
    points[0].timestamp +
    Math.max(0, Math.min(1, ratio)) *
      (points.at(-1)!.timestamp - points[0].timestamp);
  let lo = 0,
    hi = points.length - 1;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (points[mid].timestamp < stamp) lo = mid + 1;
    else hi = mid;
  }
  return lo > 0 &&
    stamp - points[lo - 1].timestamp < points[lo].timestamp - stamp
    ? lo - 1
    : lo;
}
