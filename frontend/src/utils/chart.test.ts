import { expect, it } from "vitest";
import { chartModel, nearestPoint } from "./chart";
const at = (day: number, price: number | null) => ({
  time: `2026-12-${String(day).padStart(2, "0")}T00:00:00Z`,
  price,
});
it("sorts and deduplicates observations without connecting missing prices or large gaps", () => {
  const chart = chartModel([
    at(5, 130),
    at(1, 100),
    at(2, null),
    at(3, 110),
    at(5, 120),
    { time: "invalid", price: 10 },
  ]);
  expect(chart.points.map((p) => p.price)).toEqual([100, 110, 120]);
  expect(chart.segments).toHaveLength(3);
  expect(chart.delta).toBe(20);
  expect(chart.percent).toBe(20);
  expect(nearestPoint(chart.points, 0.5)).toBe(1);
  expect(nearestPoint(chart.points, -1)).toBe(0);
  expect(nearestPoint(chart.points, 2)).toBe(2);
});
it("never calculates returns from a single point or invalid prices", () => {
  const chart = chartModel([at(1, 0), at(2, NaN), at(3, -1), at(4, 100)]);
  expect(chart.delta).toBeNull();
  expect(chart.percent).toBeNull();
  expect(chart.x(chart.start.timestamp)).toBe(450);
  expect(Number.isFinite(chart.y(100))).toBe(true);
  expect(chartModel([]).low).toBeNull();
});
