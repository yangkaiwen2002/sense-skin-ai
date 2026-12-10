import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import PriceChart from "./PriceChart";
import { workspaceRequest } from "../services/workspace";
vi.mock("../services/workspace", () => ({ workspaceRequest: vi.fn() }));
const mock = vi.mocked(workspaceRequest);
const series = {
  kind: "observed",
  platform: "BUFF",
  source: "buff_market",
  interval: "每日最后快照",
  note: "真实快照",
  is_stale: false,
  points: [
    { time: "2026-12-01T00:00:00Z", price: 100 },
    { time: "2026-12-02T00:00:00Z", price: 120 },
  ],
};
beforeEach(() => mock.mockReset());
afterEach(cleanup);
it("moves the price and timestamp with the accessible time slider and changes ranges", async () => {
  mock.mockResolvedValue(series);
  render(<PriceChart itemId={1} />);
  const slider = await screen.findByRole("slider");
  expect(slider.getAttribute("aria-valuetext")).toContain("120.00");
  fireEvent.change(slider, { target: { value: "0" } });
  expect(slider.getAttribute("aria-valuetext")).toContain("100.00");
  expect(screen.getByText(/所选时刻/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "1周" }));
  await waitFor(() => expect(mock.mock.calls.at(-1)?.[0]).toContain("days=7"));
});
it("starts from real data and only loads a simulation after explicit selection", async () => {
  mock.mockResolvedValue({ ...series, points: [] });
  render(<PriceChart itemId={2} />);
  await screen.findByText("这个区间还没有真实历史");
  expect(mock.mock.calls[0][0]).toContain("kind=observed");
  fireEvent.click(screen.getByRole("button", { name: "体验模拟走势" }));
  await waitFor(() =>
    expect(mock.mock.calls.at(-1)?.[0]).toContain("kind=demo"),
  );
  expect(screen.getByText("独立模拟场景 · 非真实价格")).toBeTruthy();
});
it("preserves a single observed point without invented returns and retries failed loads", async () => {
  mock
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue({ ...series, points: series.points.slice(0, 1) });
  render(<PriceChart itemId={3} />);
  await screen.findByText("offline");
  fireEvent.click(screen.getByRole("button", { name: "重试走势" }));
  await screen.findByText("仅一个采集点，尚不能计算涨跌");
  expect((screen.getByRole("slider") as HTMLInputElement).disabled).toBe(true);
});
it("disables collection during a request and refreshes the real series after success", async () => {
  let finish: (value: unknown) => void = () => {};
  mock.mockImplementation((path, options) =>
    options?.method === "POST"
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : Promise.resolve(series),
  );
  const changed = vi.fn();
  render(<PriceChart itemId={1} onRefresh={changed} />);
  await screen.findByRole("slider");
  fireEvent.click(screen.getByRole("button", { name: "采集真实报价" }));
  expect(
    (screen.getByRole("button", { name: "采集中…" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  finish({
    status: "success",
    message: "已保存真实快照",
    items: [{ source: "BUFF", status: "ok" }],
  });
  await screen.findByText("已保存真实快照");
  expect(changed).toHaveBeenCalledOnce();
  expect(mock.mock.calls.find((c) => c[1]?.method === "POST")?.[1]?.body).toBe(
    '{"providers":["BUFF"]}',
  );
});
