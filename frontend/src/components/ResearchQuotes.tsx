import { quoteState, type Quote } from "../utils/quantitative";
import { formatCNY, formatPercent } from "../utils/formatters";
import QuoteSource from "./QuoteSource";

type EvidenceQuote = Quote & {
  source?: string;
  observed_days_30d?: number;
  return_7d?: number | null;
  liquidity_score?: number | null;
};
type Source = {
  id: string;
  title: string;
  kind: string;
  data?: {
    overview?: {
      platforms: EvidenceQuote[];
      catalog?: { quote_scope?: string };
    };
  };
};

export default function ResearchQuotes({
  sources = [],
  runId,
}: {
  sources?: Source[];
  runId: string;
}) {
  const groups = sources
    .filter((s) => s.kind === "market")
    .map((s) => ({
      source: s,
      quotes: s.data?.overview?.platforms || [],
    }));
  if (groups.length < 2) return null;
  const now = Date.now();
  // A fresh quote on one venue cannot make a different venue comparable.
  const shared = groups[0].quotes.find(
    (q) =>
      q.platform &&
      q.source &&
      q.source !== "unknown" &&
      groups.every((g) =>
        g.quotes.some(
          (p) =>
            p.platform === q.platform &&
            p.source === q.source &&
            quoteState(p, now) === "observed",
        ),
      ),
  );
  const rows = groups.map(({ source, quotes }) => ({
    source,
    quote: shared
      ? quotes.find(
          (q) =>
            q.platform === shared.platform &&
            q.source === shared.source &&
            quoteState(q, now) === "observed",
        )
      : quotes[0],
  }));
  const prices = rows.map((r) => r.quote?.current_price ?? 0);
  const gap = shared ? Math.max(...prices) - Math.min(...prices) : null;
  return (
    <section className="research-prices" aria-label="本轮报价对比">
      <header>
        <strong>本轮报价对比</strong>
        <span>
          {gap !== null
            ? shared?.platform + " 挂牌价最高与最低相差 " + formatCNY(gap)
            : "缺少同平台有效采集，暂不计算差额"}
        </span>
      </header>
      {rows.map(({ quote, source }) => (
        <div key={source.id} className="research-price-row">
          <div>
            <a
              href={"#source-" + runId + "-" + source.id}
              onClick={() => {
                const details = document.getElementById(
                  "source-" + runId + "-" + source.id,
                );
                if (details instanceof HTMLDetailsElement) details.open = true;
              }}
            >
              {source.title} · {source.id}
            </a>
            {quote ? (
              <QuoteSource quote={quote} compact />
            ) : (
              <small>暂无报价</small>
            )}
            {source.data?.overview?.catalog?.quote_scope?.includes("相位") && (
              <small>同名市场聚合，不区分相位</small>
            )}
          </div>
          <div>
            <b>{formatCNY(quote?.current_price)}</b>
            <small>{quote?.platform || "无平台数据"}</small>
          </div>
          <div>
            <b>{formatPercent(quote?.return_7d)}</b>
            <small>7 日变化</small>
          </div>
          <div>
            <b>{quote?.observed_days_30d ?? "—"} / 30</b>
            <small>有效天数</small>
          </div>
          <div>
            <b>{quote?.liquidity_score ?? "—"}</b>
            <small>流动性评分</small>
          </div>
        </div>
      ))}
      <p>
        来自本轮保存的快照。差额仅比较 24
        小时内同平台的真实挂牌价。缺少同源端点时不计算涨跌，流动性为规则评分。
      </p>
    </section>
  );
}
