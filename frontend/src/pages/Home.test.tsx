import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import Home from "./Home";
import { getItemBatch } from "../services/api";

const item = (id: number) => ({
  id,
  item_name: "测试饰品 " + id,
  weapon_type: "步枪",
  buff_mapped: id === 1,
  current_price: null,
});
function setup(fail = false) {
  const fetcher = vi.fn(async (input: string) => {
    const url = new URL(input, "http://localhost");
    if (url.pathname === "/api/items/catalog") {
      if (fail) {
        fail = false;
        return new Response("failed", { status: 500 });
      }
      const id = Number(url.searchParams.get("offset")) + 1;
      return Response.json({
        items: [item(id)],
        total: 25,
        catalog_total: 25,
        categories: ["步枪"],
        exteriors: [],
      });
    }
    return Response.json({ events: [], opportunities: [] });
  });
  vi.stubGlobal("fetch", fetcher);
  render(
    <MemoryRouter>
      <Home />
    </MemoryRouter>,
  );
  return fetcher;
}
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("changes the catalog alone and retains selected items between pages", async () => {
  const scroll = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  try {
    const fetcher = setup();
    fireEvent.click(await screen.findByLabelText("加入对比 测试饰品 1"));
    fireEvent.click(screen.getByRole("button", { name: "下一页" }));
    fireEvent.click(await screen.findByLabelText("加入对比 测试饰品 25"));
    const to = screen
      .getByRole("link", { name: "AI 对比研究" })
      .getAttribute("href")!;
    expect(new URL(to, "http://localhost").searchParams.getAll("item")).toEqual(
      ["1", "25"],
    );
    fireEvent.click(screen.getByRole("button", { name: "步枪" }));
    await screen.findByLabelText("采集 BUFF 测试饰品 1");
    const calls = fetcher.mock.calls.map(([path]) => path);
    expect(calls.filter((p) => p.includes("/items/catalog"))).toHaveLength(3);
    expect(calls.filter((p) => p.includes("/market/news"))).toHaveLength(1);
    expect(calls.filter((p) => p.includes("/opportunities"))).toHaveLength(1);
  } finally {
    HTMLElement.prototype.scrollIntoView = scroll;
  }
});
it("retries a failed catalog without losing the view or reloading the news", async () => {
  const fetcher = setup(true);
  await screen.findByText(/暂时无法载入市场数据/);
  fireEvent.click(screen.getByRole("button", { name: /重试|重新加载/ }));
  await screen.findByLabelText("采集 BUFF 测试饰品 1");
  fireEvent.click(screen.getByLabelText("列表视图"));
  expect(screen.getByLabelText("列表视图").getAttribute("aria-pressed")).toBe(
    "true",
  );
  await waitFor(() =>
    expect(
      fetcher.mock.calls.filter(([url]) => url.includes("/market/news")),
    ).toHaveLength(1),
  );
});
it("does not misattribute missing or reordered watchlist data", async () => {
  const fetcher = vi.fn(async () => Response.json([item(3), null, item(2)]));
  vi.stubGlobal("fetch", fetcher);
  const rows: ({ item_id: number } | null)[] = await getItemBatch(
    [3, 2, 1],
    undefined,
  );
  expect(rows.map((row) => row?.item_id ?? null)).toEqual([3, null, null]);
  expect(fetcher).toHaveBeenCalledOnce();
});
