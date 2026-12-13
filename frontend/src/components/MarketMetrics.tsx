import { catalogMetrics, type Quote } from "../utils/quantitative";
import { formatCNY } from "../utils/formatters";

type Props = {
  items: Quote[];
  total: number;
  matched?: number;
  loading: boolean;
  failed: boolean;
  metrics?: ReturnType<typeof catalogMetrics>;
  onSource?: (value: string) => void;
  source?: string;
};

const number = (n: number) => n.toLocaleString("zh-CN");
export default function MarketMetrics({
  items,
  total,
  matched,
  loading,
  failed,
  metrics,
  onSource,
  source,
}: Props) {
  const data = metrics || catalogMetrics(items);
  const count = matched ?? items.length;
  if (failed)
    return (
      <p className="quant-unavailable">数据未完整载入，暂不计算市场指标。</p>
    );
  if (loading && !metrics)
    return (
      <div className="market-stats is-loading" role="status">
        正在统计当前筛选的数据…
      </div>
    );
  const { observed, stale, demo, missing, unknown } = data.counts;
  const max = Math.max(...data.buckets.map((x) => x.count), 1);
  return (
    <section
      className="market-stats"
      aria-label="当前筛选量化概览"
      aria-busy={loading}
    >
      <div>
        <span>匹配规格</span>
        <strong>
          {number(count)} <small>/ {number(total)}</small>
        </strong>
        <p>
          暂无报价 {number(missing)} · 过期 {number(stale)}
        </p>
      </div>
      <button
        type="button"
        onClick={() => onSource?.(source === "fresh" ? "" : "fresh")}
        aria-pressed={source === "fresh"}
        title="筛选近24小时真实采集"
      >
        <span>
          <i className="fresh-indicator" />
          24 小时内真实报价
        </span>
        <strong>
          {number(observed)} <small>件</small>
        </strong>
        <p>
          演示 {number(demo)} · 未核验 {number(unknown)}
        </p>
      </button>
      <div>
        <span>
          {data.sample ? (observed ? "真实报价" : "演示报价") : "挂牌价"}中位数
        </span>
        <strong>{formatCNY(data.median)}</strong>
        <p>
          {data.sample ? (
            <>
              {formatCNY(data.min)} – {formatCNY(data.max)}
            </>
          ) : (
            "暂无有效价格样本"
          )}
        </p>
      </div>
      <div className="market-buckets">
        <span>
          价格分布{" "}
          <small>
            {data.sample ? (observed ? "采集" : "演示") : "样本"}{" "}
            {number(data.sample)} 件
          </small>
        </span>
        <div
          role="img"
          aria-label={data.buckets
            .map((b) => b.label + " " + b.count + "件")
            .join("，")}
        >
          {data.buckets.map((b, i) => (
            <div key={b.label} title={b.label + " · " + b.count + " 件"}>
              <b>{b.count}</b>
              <i style={{ height: (b.count / max) * 22 + "px" }} />
              <small>{["<100", "100–1千", "1千–1万", "≥1万"][i]}</small>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
