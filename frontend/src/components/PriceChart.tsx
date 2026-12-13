import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowsClockwise,
  ChartLineUp,
  ArrowUpRight,
  ArrowDownRight,
} from "@phosphor-icons/react";
import { workspaceRequest } from "../services/workspace";
import { chartModel, nearestPoint, type PricePoint } from "../utils/chart";
import { formatCNY } from "../utils/formatters";
interface Series {
  points: PricePoint[];
  kind: "observed" | "demo";
  source: string | null;
  platform: string;
  as_of: string | null;
  is_stale: boolean;
  interval: string;
  note: string;
}
interface Refresh {
  status: string;
  message: string;
  items?: { source: string; status: string }[];
}
const ranges = [
  [1, "1日"],
  [7, "1周"],
  [30, "1月"],
  [90, "3月"],
  [365, "1年"],
] as const;
const stamp = (value: string, full = true) =>
  new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Hong_Kong",
    month: "2-digit",
    day: "2-digit",
    ...(full ? { hour: "2-digit", minute: "2-digit", hour12: false } : {}),
  }).format(new Date(value));
import { collectionMessage } from "../utils/collection";
export default function PriceChart({
  itemId,
  initialPlatform,
  quoteScope,
  onRefresh,
}: {
  itemId: number;
  initialPlatform?: string;
  quoteScope?: string;
  onRefresh?: () => void;
}) {
  const [days, setDays] = useState(30),
    [platform, setPlatform] = useState(
      initialPlatform === "Steam" ? "Steam" : "BUFF",
    ),
    [kind, setKind] = useState<"observed" | "demo">("observed");
  const [series, setSeries] = useState<Series | null>(null),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [reload, setReload] = useState(0);
  const [active, setActive] = useState<number | null>(null),
    [dragging, setDragging] = useState(false),
    [refreshing, setRefreshing] = useState(false),
    [refresh, setRefresh] = useState<Refresh | null>(null);
  const plot = useRef<SVGSVGElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setSeries(null);
    setError("");
    setActive(null);
    workspaceRequest<Series>(
      `/items/${itemId}/series?days=${days}&platform=${encodeURIComponent(platform)}&kind=${kind}`,
      { signal: controller.signal },
    )
      .then((data) => {
        if (!controller.signal.aborted) setSeries(data);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError((e as Error).message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [itemId, days, platform, kind, reload]);
  useEffect(() => {
    setRefresh(null);
  }, [itemId, platform]);
  const chart = useMemo(
    () =>
      chartModel(
        series?.points || [],
        days === 1 ? 90 * 60_000 : 36 * 3600_000,
      ),
    [series, days],
  );
  const selected = chart.points[active ?? chart.points.length - 1];
  const delta =
    selected && chart.start && chart.points.length > 1
      ? selected.price - chart.start.price
      : null;
  const percent = delta !== null ? (delta / chart.start.price) * 100 : null;
  const up = (delta ?? 0) >= 0;
  async function collect() {
    setRefreshing(true);
    setRefresh(null);
    try {
      const result = await workspaceRequest<Refresh>(
        `/items/${itemId}/refresh`,
        { method: "POST", body: JSON.stringify({ providers: [platform] }) },
      );
      setRefresh(result);
      setKind("observed");
      setReload((n) => n + 1);
      onRefresh?.();
    } catch (e) {
      setRefresh({ status: "error", message: (e as Error).message });
    } finally {
      setRefreshing(false);
    }
  }
  function selectAt(clientX: number) {
    const rect = plot.current?.getBoundingClientRect();
    if (!rect || !chart.points.length) return;
    const ratio = (((clientX - rect.left) / rect.width) * 900 - 24) / 852;
    setActive(nearestPoint(chart.points, ratio));
  }
  return (
    <section
      id="history"
      className="surface-card stock-chart analysis-section"
      aria-label="交互价格走势"
    >
      <div className="stock-toolbar">
        <div>
          <span className="eyebrow">PRICE HISTORY</span>
          <h2>价格走势</h2>
        </div>
        <div className="chart-source-controls">
          <label>
            平台
            <select
              aria-label="走势图平台"
              disabled={refreshing}
              value={platform}
              onChange={(e) => setPlatform(e.target.value)}
            >
              <option>BUFF</option>
              <option>Steam</option>
            </select>
          </label>
          <button
            className="action-secondary"
            disabled={refreshing}
            onClick={collect}
          >
            <ArrowsClockwise size={16} />
            {refreshing ? "采集中…" : "采集真实报价"}
          </button>
        </div>
      </div>
      <div className="chart-mode" role="group" aria-label="走势数据类型">
        <button
          className={kind === "observed" ? "active" : ""}
          aria-pressed={kind === "observed"}
          onClick={() => setKind("observed")}
        >
          真实采集
        </button>
        <button
          className={kind === "demo" ? "active" : ""}
          aria-pressed={kind === "demo"}
          onClick={() => setKind("demo")}
        >
          模拟走势
        </button>
        <span>
          {kind === "demo"
            ? "独立模拟场景 · 非真实价格"
            : `${platform} · CNY · 最低挂牌价`}
        </span>
      </div>
      {quoteScope?.includes("相位") && (
        <p className="notice">
          {quoteScope}。此报价不能用作稀有相位的单独估值。
        </p>
      )}
      {refresh && (
        <div
          className={`notice ${refresh.status === "error" ? "notice-error" : ""}`}
          role={refresh.status === "error" ? "alert" : "status"}
        >
          <p>{refresh.message}</p>
          {refresh.items?.map((r, i) => (
            <p key={i}>
              {r.source}：{collectionMessage(r.status)}
            </p>
          ))}
        </div>
      )}
      <div className="stock-price" aria-busy={loading}>
        <strong>
          {loading ? "—" : selected ? formatCNY(selected.price) : "暂无报价"}
        </strong>
        <p
          className={
            delta === null
              ? "muted-copy"
              : up
                ? "chart-positive"
                : "chart-negative"
          }
        >
          {delta !== null ? (
            <>
              {up ? <ArrowUpRight size={17} /> : <ArrowDownRight size={17} />}{" "}
              {delta >= 0 ? "+" : "−"}
              {formatCNY(Math.abs(delta))}（{percent! >= 0 ? "+" : ""}
              {percent?.toFixed(2)}%）
              <span>{active !== null ? "对比区间首点" : "区间变化"}</span>
            </>
          ) : (
            <span>
              {selected
                ? "仅一个采集点，尚不能计算涨跌"
                : "采集后将从真实快照开始积累"}
            </span>
          )}
        </p>
        <small>
          {selected
            ? `${stamp(selected.time)} · UTC+8${active !== null ? " · 所选时刻" : ""}`
            : "时间随采集记录显示"}
          {series?.is_stale ? " · 快照已过期" : ""}
        </small>
      </div>
      {loading ? (
        <div className="chart-state" role="status">
          正在加载价格序列…
        </div>
      ) : error ? (
        <div className="chart-state" role="alert">
          <p>{error}</p>
          <button
            className="action-secondary"
            onClick={() => setReload((n) => n + 1)}
          >
            重试走势
          </button>
        </div>
      ) : chart.points.length === 1 ? (
        <div className="single-quote">
          <ChartLineUp size={24} />
          <p>
            当前区间只有一个有效价格。
            {days > 7
              ? "长周期每天保留最后一笔，可切换到 1 周查看日内采样。"
              : "记录下一笔不同时间的报价后即可比较。"}
          </p>
        </div>
      ) : !chart.points.length ? (
        <div className="chart-state">
          <ChartLineUp size={40} weight="light" />
          <h3>这个区间还没有真实历史</h3>
          <p>采集真实报价后会保留快照。也可以切到模拟走势体验拖动交互。</p>
          <button className="action-secondary" onClick={() => setKind("demo")}>
            体验模拟走势
          </button>
        </div>
      ) : (
        <div
          className={`stock-plot ${up ? "chart-positive" : "chart-negative"}`}
        >
          <svg
            ref={plot}
            viewBox="0 0 900 280"
            preserveAspectRatio="none"
            role="img"
            aria-label={`${platform} ${days}天${kind === "demo" ? "模拟" : "真实"}价格走势，${chart.points.length}个采样点`}
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture?.(e.pointerId);
              setDragging(true);
              selectAt(e.clientX);
            }}
            onPointerMove={(e) => {
              if (e.pointerType !== "touch" || dragging) selectAt(e.clientX);
            }}
            onPointerUp={(e) => {
              setDragging(false);
              e.currentTarget.releasePointerCapture?.(e.pointerId);
            }}
            onPointerCancel={() => {
              setDragging(false);
              setActive(null);
            }}
            onPointerLeave={() => {
              if (!dragging) setActive(null);
            }}
          >
            <line
              x1="24"
              x2="876"
              y1={chart.y(chart.start.price)}
              y2={chart.y(chart.start.price)}
              className="chart-baseline"
            />
            {chart.segments.map((path, i) => (
              <path
                key={i}
                d={path}
                fill="none"
                stroke="currentColor"
                strokeWidth="2.6"
                vectorEffect="non-scaling-stroke"
              />
            ))}
            {chart.points.map((p) => (
              <circle
                key={p.time}
                cx={chart.x(p.timestamp)}
                cy={chart.y(p.price)}
                r={chart.points.length < 3 ? 4 : 2}
                fill="currentColor"
              />
            ))}
            {active !== null && selected && (
              <>
                <line
                  x1={chart.x(selected.timestamp)}
                  x2={chart.x(selected.timestamp)}
                  y1="18"
                  y2="270"
                  className="chart-crosshair"
                />
                <circle
                  cx={chart.x(selected.timestamp)}
                  cy={chart.y(selected.price)}
                  r="5"
                  fill="currentColor"
                  stroke="white"
                  strokeWidth="2"
                />
              </>
            )}
          </svg>
          <div className="chart-date-axis">
            <span>{stamp(chart.start.time, false)}</span>
            <span>{stamp(chart.end!.time, false)}</span>
          </div>
        </div>
      )}
      {!!chart.points.length && (
        <label className="chart-scrubber">
          {chart.points.length > 1
            ? "拖动图表查看价格，也可用左右方向键移动时间滑块"
            : "需要至少两个采样点才能拖动"}
          <input
            aria-label="查看历史价格的时间滑块"
            type="range"
            min={0}
            max={Math.max(0, chart.points.length - 1)}
            value={active ?? chart.points.length - 1}
            disabled={chart.points.length < 2}
            aria-valuetext={
              selected
                ? `${stamp(selected.time)} ${formatCNY(selected.price)}`
                : ""
            }
            onChange={(e) => setActive(Number(e.target.value))}
          />
        </label>
      )}
      <div className="chart-ranges" role="group" aria-label="价格时间区间">
        {ranges.map(([n, label]) => (
          <button
            key={n}
            aria-pressed={days === n}
            className={days === n ? "active" : ""}
            onClick={() => setDays(n)}
          >
            {label}
          </button>
        ))}
      </div>
      <dl className="chart-extremes">
        <div>
          <dt>区间最高</dt>
          <dd>{formatCNY(chart.high)}</dd>
        </div>
        <div>
          <dt>区间最低</dt>
          <dd>{formatCNY(chart.low)}</dd>
        </div>
        <div>
          <dt>有效采样点</dt>
          <dd>
            {loading ? "—" : chart.points.length}
            <small> / {series?.interval || "待载入"}</small>
          </dd>
        </div>
      </dl>
      <p className="chart-note">
        {series?.note || "真实序列和模拟序列分开展示。"}
        {platform === "Steam" && kind === "observed"
          ? " Steam 钱包价不可直接提现。"
          : ""}
      </p>
      {!!chart.points.length && (
        <details className="chart-data-table">
          <summary>查看价格数据与计算口径</summary>
          <p>
            涨跌以区间首个有效点为基准；单个点不计算涨跌。时间间隔过大时折线断开，不补零、不外推。数据源：
            {series?.source}。
          </p>
          <div tabIndex={0} aria-label="价格数据表，可滚动">
            <table>
              <thead>
                <tr>
                  <th>时间（UTC+8）</th>
                  <th>参考价</th>
                </tr>
              </thead>
              <tbody>
                {chart.points.map((p) => (
                  <tr key={p.time}>
                    <td>{stamp(p.time)}</td>
                    <td>{formatCNY(p.price)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}
