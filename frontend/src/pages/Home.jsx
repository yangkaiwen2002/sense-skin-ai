import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowRight,
  ArrowsClockwise,
  ChartLineUp,
  Lightning,
  ListBullets,
  MagnifyingGlass,
  Sparkle,
  SquaresFour,
  X,
} from "@phosphor-icons/react";
import MarketItem from "../components/MarketItem";
import MarketMetrics from "../components/MarketMetrics";
import OpportunityPanel from "../components/OpportunityPanel";
import NewsPanel from "../components/NewsPanel";
import Button from "../components/ui/Button";
import EmptyState from "../components/ui/EmptyState";
import Skeleton from "../components/ui/Skeleton";
import ErrorState from "../components/ui/ErrorState";
import useWatchlist from "../hooks/useWatchlist";
import {
  getCatalog,
  getOpportunities,
  getMarketSummary,
  getMarketEvents,
  seedDatabase,
  refreshPrices,
  refreshEvents,
  getMarketNews,
} from "../services/api";
import { workspaceRequest } from "../services/workspace";
import { collectionMessage } from "../utils/collection";

const size = 24;
const sources = {
  "": "全部来源",
  fresh: "24h 真实采集",
  observed: "全部采集报价",
  demo: "演示数据",
  stale: "已过期",
  legacy_unknown: "来源未核验",
  missing: "等待采集",
};
const sorts = {
  "": "默认顺序",
  recent: "最新采集",
  "price-asc": "价格从低到高",
  "price-desc": "价格从高到低",
};

function Options({ label, values, value, onChange }) {
  return (
    <label className="market-dropdown">
      {label}
      <select
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {Object.entries(values).map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

function Pagination({ page, total, onChange }) {
  const pages = Math.ceil(total / size);
  if (pages <= 1) return null;
  return (
    <nav className="market-pager" aria-label="目录翻页">
      <button
        className="action-secondary"
        disabled={!page}
        onClick={() => onChange(page - 1)}
      >
        上一页
      </button>
      <form
        key={page}
        onSubmit={(e) => {
          e.preventDefault();
          const next = Number(new FormData(e.currentTarget).get("page"));
          if (Number.isInteger(next) && next >= 1 && next <= pages)
            onChange(next - 1);
        }}
      >
        <input
          name="page"
          aria-label="页码"
          type="number"
          min="1"
          max={pages}
          required
          defaultValue={page + 1}
        />{" "}
        / {pages}
        <button>跳转</button>
      </form>
      <button
        className="action-secondary"
        disabled={page + 1 >= pages}
        onClick={() => onChange(page + 1)}
      >
        下一页
      </button>
    </nav>
  );
}

function ResearchTray({ items, onRemove, onClear }) {
  const params = new URLSearchParams(items.map((i) => ["item", i.id]));
  params.set(
    "q",
    items.length > 1
      ? "比较这些饰品的真实挂牌价、7 日变化和流动性。标明平台、时间和缺失的证据。"
      : "核对这件饰品的挂牌价、7 日变化和风险，区分真实采集与演示数据。",
  );
  return (
    <aside className="market-tray" aria-label="已选对比">
      <strong>已选 {items.length} / 3</strong>
      <div>
        {items.map((item) => (
          <button
            key={item.id}
            title={item.item_name}
            aria-label={"取消对比 " + item.item_name}
            onClick={() => onRemove(item)}
          >
            <span>{item.item_name}</span>
            <X />
          </button>
        ))}
      </div>
      <button onClick={onClear}>清空</button>
      <Link className="ai-action" to={"/research?" + params}>
        <Sparkle weight="fill" size={16} />
        {items.length > 1 ? "AI 对比研究" : "AI 研究"}
        <ArrowRight />
      </Link>
    </aside>
  );
}

export default function Home() {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") || "",
    category = params.get("category") || "",
    exterior = params.get("exterior") || "";
  const source = Object.hasOwn(sources, params.get("source"))
    ? params.get("source")
    : "";
  const sort = Object.hasOwn(sorts, params.get("sort"))
    ? params.get("sort")
    : "";
  const page = Math.min(
    4000,
    Math.max(0, Math.floor(Number(params.get("page")) || 0)),
  );
  const list = params.get("view") === "list";
  const [draft, setDraft] = useState(query);
  const [composing, setComposing] = useState(false);
  const [catalog, setCatalog] = useState(null),
    [loading, setLoading] = useState(true),
    [failed, setFailed] = useState(false);
  const [reload, setReload] = useState(0),
    [contextReload, setContextReload] = useState(0);
  const [signals, setSignals] = useState(null),
    [news, setNews] = useState(null),
    [newsReload, setNewsReload] = useState(0);
  const [busy, setBusy] = useState(""),
    [notice, setNotice] = useState(null),
    [selected, setSelected] = useState([]);
  const { ids, toggle, error } = useWatchlist();
  const results = useRef(null);
  const items = catalog?.items || [];
  const filter = (key, value) => {
    const next = new URLSearchParams(params);
    if (!["view", "page"].includes(key)) next.delete("page");
    if (!value) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };
  const clear = () => {
    setDraft("");
    setParams(list ? { view: "list" } : {}, { replace: true });
  };
  useEffect(() => setDraft(query), [query]);
  useEffect(() => {
    if (draft.trim() === query || composing) return;
    const timer = setTimeout(() => filter("q", draft.trim()), 250);
    return () => clearTimeout(timer);
  }, [draft, query, composing, params]);
  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setFailed(false);
    getCatalog(
      {
        q: query,
        category,
        exterior,
        sort: sort || "default",
        source,
        offset: page * size,
        limit: size,
      },
      ctrl.signal,
    ).then((data) => {
      if (ctrl.signal.aborted) return;
      if (data && page > 0 && page * size >= data.total) {
        setParams(
          (prev) => {
            const next = new URLSearchParams(prev);
            next.delete("page");
            return next;
          },
          { replace: true },
        );
        return;
      }
      setCatalog(data);
      setFailed(!data);
      setLoading(false);
    });
    return () => ctrl.abort();
  }, [query, category, exterior, source, sort, page, reload]);
  useEffect(() => {
    let ignore = false;
    Promise.all([
      getOpportunities(8),
      getMarketSummary(),
      getMarketEvents(),
    ]).then(([opp, summary, events]) => {
      if (!ignore) setSignals({ opp, summary, events });
    });
    return () => {
      ignore = true;
    };
  }, [contextReload]);
  useEffect(() => {
    let ignore = false;
    getMarketNews().then((data) => {
      if (!ignore) setNews(data || false);
    });
    return () => {
      ignore = true;
    };
  }, [newsReload]);
  async function act(kind, fn, item, provider) {
    setBusy(kind);
    setNotice(null);
    try {
      const result = await fn();
      if (!result) throw new Error("连接失败，请检查网络后重试。");
      const failed = ["error", "busy", "partial"].includes(result.status);
      const status = result.items?.[0]?.status;
      const message =
        item && status
          ? item.item_name + " · " + provider + " " + collectionMessage(status)
          : result.message ||
            (kind === "seed"
              ? "已载入演示数据"
              : "已更新工作区，新增 " + (result.fetched || 0) + " 条");
      setNotice({ message, failed });
      if (kind === "news") setNewsReload((n) => n + 1);
      else if (!failed || result.fetched) {
        setReload((n) => n + 1);
        setContextReload((n) => n + 1);
      }
    } catch (e) {
      setNotice({ message: e.message || "操作失败，请重试", failed: true });
    } finally {
      setBusy("");
    }
  }
  const collect = (item, provider) =>
    act(
      item.id,
      () =>
        workspaceRequest("/items/" + item.id + "/refresh", {
          method: "POST",
          body: JSON.stringify({ providers: [provider] }),
        }),
      item,
      provider,
    );
  const choose = (item) =>
    setSelected((prev) =>
      prev.some((i) => i.id === item.id)
        ? prev.filter((i) => i.id !== item.id)
        : [...prev, item].slice(0, 3),
    );
  const filtered = !!(query || category || exterior || source || sort || page);
  return (
    <div className="market-container market-workbench">
      <header className="market-head">
        <h1>饰品市场</h1>
        <form
          role="search"
          onSubmit={(e) => {
            e.preventDefault();
            filter("q", draft.trim());
          }}
        >
          <MagnifyingGlass size={20} />
          <input
            type="text"
            maxLength={200}
            aria-label="搜索市场饰品"
            placeholder="搜索饰品、皮肤或英文名称"
            autoComplete="off"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onCompositionStart={() => setComposing(true)}
            onCompositionEnd={() => setComposing(false)}
          />
          {!!draft && (
            <button
              type="button"
              aria-label="清除搜索"
              onClick={() => {
                setDraft("");
                filter("q", "");
              }}
            >
              <X size={17} />
            </button>
          )}
          <button type="submit">搜索</button>
        </form>
        <Link to="/research" className="ai-action">
          <Sparkle size={18} weight="fill" />
          AI 研究
        </Link>
      </header>
      <MarketMetrics
        items={items}
        total={catalog?.catalog_total || 0}
        matched={catalog?.total}
        metrics={catalog?.metrics}
        loading={loading}
        failed={failed}
        source={source}
        onSource={(v) => filter("source", v)}
      />
      <div className="market-bulletin">
        <NewsPanel
          news={news?.events || []}
          failed={news === false}
          loading={news === null}
          syncing={busy === "news"}
          disabled={!!busy}
          onSync={() => act("news", refreshEvents)}
          onRetry={() => setNewsReload((n) => n + 1)}
        />
        <details>
          <summary>统计口径</summary>
          <p>
            统计当前筛选下全部规格，每件取最新有效的人民币最低挂牌价，优先真实采集。中位数和分布仅取
            24
            小时内的真实样本，没有真实样本时单独展示演示分布。未核验、过期和无报价的规格不计入。7
            日变化要求同平台同来源在今天及 7 天前都有记录，按 UTC 日计算。
          </p>
        </details>
      </div>
      <section ref={results} id="market-catalog" aria-label="饰品目录">
        <div className="market-tools">
          <div className="market-types" role="group" aria-label="饰品类型">
            {["", ...(catalog?.categories || [])].map((c) => (
              <button
                type="button"
                key={c}
                aria-pressed={category === c}
                onClick={() => filter("category", c)}
              >
                {c || "全部"}
              </button>
            ))}
          </div>
          <div className="market-options">
            <Options
              label="饰品外观"
              values={{
                "": "全部外观",
                ...Object.fromEntries(
                  (catalog?.exteriors || []).map((v) => [v, v]),
                ),
              }}
              value={exterior}
              onChange={(v) => filter("exterior", v)}
            />
            <Options
              label="报价来源"
              values={sources}
              value={source}
              onChange={(v) => filter("source", v)}
            />
            <Options
              label="价格排序"
              values={sorts}
              value={sort}
              onChange={(v) => filter("sort", v)}
            />
            <div role="group" className="market-view" aria-label="切换视图">
              <button
                aria-label="网格视图"
                aria-pressed={!list}
                onClick={() => filter("view", "")}
              >
                <SquaresFour size={18} weight="fill" />
              </button>
              <button
                aria-label="列表视图"
                aria-pressed={list}
                onClick={() => filter("view", "list")}
              >
                <ListBullets size={19} weight="bold" />
              </button>
            </div>
          </div>
        </div>
        <div className="market-count">
          <span aria-live="polite">
            {failed
              ? "无法读取目录"
              : loading
                ? "正在更新行情…"
                : "共 " + catalog.total.toLocaleString() + " 个规格"}
          </span>
          {filtered && <button onClick={clear}>重置筛选</button>}
          <button
            disabled={!!busy || loading || !items.length}
            onClick={() => act("prices", refreshPrices)}
          >
            <ArrowsClockwise
              size={15}
              className={busy === "prices" ? "animate-spin" : ""}
            />
            更新工作区报价
          </button>
        </div>
        {error && (
          <p role="alert" className="notice notice-error">
            {error}
          </p>
        )}
        {notice && (
          <div
            className={
              "market-notice notice " +
              (notice.failed ? "notice-error" : "notice-success")
            }
            role={notice.failed ? "alert" : "status"}
          >
            <span>{notice.message}</span>
            <button aria-label="关闭提示" onClick={() => setNotice(null)}>
              <X size={18} />
            </button>
          </div>
        )}
        {failed ? (
          <ErrorState
            message="暂时无法载入市场数据，请稍后重试。"
            onRetry={() => setReload((n) => n + 1)}
          />
        ) : !loading && catalog.catalog_total === 0 ? (
          <EmptyState
            icon={MagnifyingGlass}
            title="还没有饰品数据"
            sub="载入示例数据，体验行情与研究功能。"
            action={
              <Button
                variant="primary"
                loading={busy === "seed"}
                disabled={!!busy}
                onClick={() => act("seed", seedDatabase)}
              >
                初始化示例数据
              </Button>
            }
          />
        ) : !loading && !items.length ? (
          <EmptyState
            icon={MagnifyingGlass}
            title="没有符合条件的饰品"
            sub="可尝试缩短关键词，或放宽外观和报价条件。"
            action={<Button onClick={clear}>清除筛选</Button>}
          />
        ) : (
          <div
            className={"market-products" + (list ? " as-list" : "")}
            aria-busy={loading}
          >
            {loading
              ? Array.from({ length: 10 }, (_, i) => (
                  <Skeleton key={i} h={list ? 82 : 280} />
                ))
              : items.map((item) => (
                  <MarketItem
                    key={item.id}
                    item={item}
                    from={"/?" + params}
                    saved={ids.includes(item.id)}
                    onSave={() => toggle(item.id)}
                    selected={selected.some((i) => i.id === item.id)}
                    full={selected.length === 3}
                    onSelect={() => choose(item)}
                    busy={busy}
                    onCollect={(provider) => collect(item, provider)}
                  />
                ))}
          </div>
        )}
        {!loading && catalog && (
          <Pagination
            page={page}
            total={catalog.total}
            onChange={(n) => {
              filter("page", n);
              results.current?.scrollIntoView({ block: "start" });
            }}
          />
        )}
      </section>
      {selected.length > 0 && (
        <ResearchTray
          items={selected}
          onRemove={choose}
          onClear={() => setSelected([])}
        />
      )}
      <section className="market-opportunities">
        <div className="market-section-title">
          <h2>
            <Lightning size={19} weight="fill" />
            规则观察
          </h2>
          <span>
            {signals?.summary?.total_items
              ? "样本 " +
                signals.summary.total_items +
                " 件 · 均分 " +
                signals.summary.avg_score +
                " / 100 · " +
                signals.summary.market_mood +
                " · 可能含演示数据"
              : "有效样本不足时不计算市场情绪"}
          </span>
        </div>
        {signals && (!signals.opp || !signals.summary || !signals.events) ? (
          <ErrorState
            message="观察数据未完整载入"
            onRetry={() => setContextReload((n) => n + 1)}
          />
        ) : (
          <OpportunityPanel
            opportunities={signals?.opp?.opportunities || []}
            loading={!signals}
          />
        )}
      </section>
      {!!signals?.events?.events?.length && (
        <section className="market-events">
          <div className="market-section-title">
            <h2>
              <ChartLineUp />
              市场事件
            </h2>
            <Link to="/news">查看全部 {signals.events.events.length} 条</Link>
          </div>
          <div className="event-list">
            {signals.events.events.slice(0, 6).map((e) => (
              <article key={e.id}>
                <span>{e.timing_label}</span>
                <strong>{e.title}</strong>
                <small>
                  {e.impact_direction === "positive"
                    ? "正面信号"
                    : e.impact_direction === "negative"
                      ? "负面信号"
                      : "混合信号"}
                </small>
              </article>
            ))}
          </div>
        </section>
      )}
      <footer className="market-footer">
        <strong>
          SenseSkin <span>AI</span>
        </strong>
        <span>CS2 饰品研究工具 · 规则评分不代表价格预测</span>
        <a
          href="https://github.com/yangkaiwen2002/sense-skin-ai"
          target="_blank"
          rel="noreferrer"
        >
          GitHub ↗
        </a>
      </footer>
    </div>
  );
}
