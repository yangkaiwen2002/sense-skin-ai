import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowUpRight,
  Books,
  MagnifyingGlass,
  Sparkle,
} from "@phosphor-icons/react";
import { workspaceRequest } from "../services/workspace";
import KnowledgeProvenance, {
  sourceLabels,
  type KnowledgeMetadata,
} from "../components/KnowledgeProvenance";
interface Entry extends KnowledgeMetadata {
  id: number;
  title: string;
  category: string;
  content: string;
  kind: string;
  exact_name?: boolean;
  retrieval_details?: { bm25_rank: number | null; tfidf_rank: number | null };
  source_record_id?: string;
}
interface Results {
  results: Entry[];
  meta: {
    total: number;
    offset: number;
    elapsed_ms: number;
    active_retrievers: string[];
  };
}
interface Stats {
  total: number;
  guides: number;
  catalog: number;
  source_count: number;
  review_due: number;
  reviewed_at: string;
  categories: Record<string, number>;
  sources: {
    id: string;
    title: string;
    url: string;
    publisher: string;
    entries: number;
  }[];
  active_retrievers: string[];
  corpus_sha256: string;
}
export default function Knowledge() {
  const [params, setParams] = useSearchParams(),
    q = params.get("q") || "",
    kind = params.get("kind") || "",
    category = params.get("category") || "",
    source = params.get("source") || "",
    mode = params.get("mode") || "lexical_rrf";
  const page = Math.min(8000, Math.max(0, Number(params.get("page")) || 0));
  const [draft, setDraft] = useState(q),
    [stats, setStats] = useState<Stats | null>(null),
    [result, setResult] = useState<Results | null>(null),
    [error, setError] = useState(""),
    [statsError, setStatsError] = useState(""),
    [loading, setLoading] = useState(true),
    [reload, setReload] = useState(0);
  const paramKey = params.toString();
  useEffect(() => {
    setDraft(q);
  }, [q]);
  useEffect(() => {
    const abort = new AbortController();
    setStatsError("");
    workspaceRequest<Stats>("/rag/knowledge/stats", { signal: abort.signal })
      .then((data) => {
        if (!abort.signal.aborted) setStats(data);
      })
      .catch((e) => {
        if (!abort.signal.aborted) setStatsError(e.message);
      });
    return () => abort.abort();
  }, [reload]);
  useEffect(() => {
    const abort = new AbortController();
    setLoading(true);
    setResult(null);
    setError("");
    const query = new URLSearchParams({
      q,
      mode,
      offset: String(page * 12),
      limit: "12",
    });
    if (kind) query.set("kind", kind);
    if (category) query.set("category", category);
    if (source) query.set("source_type", source);
    workspaceRequest<Results>(`/rag/knowledge?${query}`, {
      signal: abort.signal,
    })
      .then((data) => {
        if (!abort.signal.aborted) setResult(data);
      })
      .catch((e) => {
        if (!abort.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!abort.signal.aborted) setLoading(false);
      });
    return () => abort.abort();
  }, [paramKey, reload]);
  function change(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "page") next.delete("page");
    if (key === "kind") next.delete("category");
    setParams(next);
  }
  const total = result?.meta.total || 0;
  return (
    <div className="page-shell knowledge-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">KNOWLEDGE EXPLORER</span>
          <h1>先查证，再判断。</h1>
          <p>从游戏规则到饰品图鉴，用可追溯的资料支撑每一次研究。</p>
        </div>
        <Link className="action-secondary" to="/research">
          <Sparkle size={18} />
          进入 AI 研究
        </Link>
      </div>
      {stats ? (
        <dl className="knowledge-stats">
          <div>
            <dt>知识条目</dt>
            <dd>{stats.total.toLocaleString()}</dd>
            <p>按来源版本固定，可重复检索</p>
          </div>
          <div>
            <dt>规则与方法</dt>
            <dd>{stats.guides.toLocaleString()}</dd>
            <p>规则、成本、风险与量化口径</p>
          </div>
          <div>
            <dt>饰品基础资料</dt>
            <dd>{stats.catalog.toLocaleString()}</dd>
            <p>中英文名称 · 按基础物品去重</p>
          </div>
          <div>
            <dt>原文来源</dt>
            <dd>{stats.source_count}</dd>
            <p>
              {stats.review_due
                ? `${stats.review_due} 条待复核`
                : `最近核验 ${stats.reviewed_at}`}
            </p>
          </div>
        </dl>
      ) : statsError ? (
        <p className="notice notice-error" role="alert">
          统计暂不可用：{statsError}
          <button onClick={() => setReload((n) => n + 1)}>重试</button>
        </p>
      ) : (
        <p role="status">正在加载知识库规模…</p>
      )}
      <section className="surface-card knowledge-search">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            change("q", draft.trim());
          }}
        >
          <label htmlFor="kb-search">
            <MagnifyingGlass size={20} />
            <span className="sr-only">搜索知识库</span>
            <input
              id="kb-search"
              placeholder="搜索皮肤中英文名、交易保护、租买成本…"
              maxLength={2000}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
            />
          </label>
          <button className="action-primary" disabled={loading}>
            搜索资料
          </button>
        </form>
        <div className="knowledge-suggestions">
          <span>试试</span>
          {["交易保护", "印花 刮除", "AK-47 Redline", "租买 成本"].map((s) => (
            <button key={s} onClick={() => change("q", s)}>
              {s}
              <ArrowUpRight size={13} />
            </button>
          ))}
        </div>
        <div className="knowledge-filters">
          <div role="group" aria-label="知识类型">
            {[
              ["", "全部"],
              ["guide", "规则与方法"],
              ["catalog", "饰品图鉴"],
            ].map(([value, label]) => (
              <button
                key={value}
                className={`filter-tab ${kind === value ? "is-active" : ""}`}
                aria-pressed={kind === value}
                onClick={() => change("kind", value)}
              >
                {label}
              </button>
            ))}
          </div>
          <label>
            分类
            <select
              aria-label="知识分类"
              value={category}
              onChange={(e) => change("category", e.target.value)}
            >
              <option value="">全部分类</option>
              {Object.entries(stats?.categories || {}).map(([name, count]) => (
                <option key={name} value={name}>
                  {name} · {count.toLocaleString()}
                </option>
              ))}
            </select>
          </label>
          <label>
            来源
            <select
              aria-label="知识来源"
              value={source}
              onChange={(e) => change("source", e.target.value)}
            >
              <option value="">全部来源</option>
              {Object.entries(sourceLabels)
                .filter(([v]) => v !== "unknown")
                .map(([v, label]) => (
                  <option key={v} value={v}>
                    {label}
                  </option>
                ))}
            </select>
          </label>
          <label>
            检索
            <select
              aria-label="关键词检索模式"
              value={mode}
              onChange={(e) => change("mode", e.target.value)}
            >
              <option value="lexical_rrf">BM25 + 字符匹配</option>
              <option value="bm25">BM25</option>
              <option value="tfidf">TF-IDF 字符匹配</option>
            </select>
          </label>
        </div>
      </section>
      <div className="knowledge-results-heading">
        <h2>
          {q ? "搜索结果" : "浏览资料"}{" "}
          <span>{loading ? "…" : total.toLocaleString()}</span>
        </h2>
        {result && q && (
          <p>
            {result.meta.active_retrievers.join(" + ")} ·{" "}
            {result.meta.elapsed_ms.toFixed(0)} ms · 排名不代表事实置信度
          </p>
        )}
      </div>
      {loading ? (
        <div className="knowledge-loading" role="status">
          正在检索本地知识库…
        </div>
      ) : error ? (
        <div className="notice notice-error" role="alert">
          <p>{error}</p>
          <button
            className="action-secondary"
            onClick={() => setReload((n) => n + 1)}
          >
            重新加载
          </button>
        </div>
      ) : !total ? (
        <div className="knowledge-empty">
          <Books size={38} weight="light" />
          <h3>没有匹配的资料</h3>
          <p>
            试试具体的商品名称、英文名称或更短的关键词；也可以清除分类限制。
          </p>
          <button className="action-secondary" onClick={() => setParams({})}>
            清除筛选
          </button>
        </div>
      ) : (
        <div className="knowledge-results">
          {result?.results.map((entry, i) => (
            <article key={entry.id} className="knowledge-entry">
              <span className="knowledge-entry-number">
                {String(page * 12 + i + 1).padStart(2, "0")}
              </span>
              <div>
                <div className="knowledge-entry-top">
                  <small>{entry.category}</small>
                  {entry.exact_name && (
                    <span className="source-badge source-observed">
                      精确名称
                    </span>
                  )}
                  <span>
                    {entry.kind === "catalog" ? "基础资料" : "规则 / 方法"}
                  </span>
                </div>
                <h3>{entry.title}</h3>
                <KnowledgeProvenance data={entry} />
                <p className="knowledge-excerpt">{entry.content}</p>
                <details>
                  <summary>展开全文与来源</summary>
                  <p className="knowledge-full-text">{entry.content}</p>
                  <ul className="knowledge-source-list">
                    {entry.sources?.map((s) => (
                      <li key={s.id}>
                        <a href={s.url} target="_blank" rel="noreferrer">
                          {s.title}
                          <ArrowUpRight size={14} />
                        </a>
                        <small>{s.publisher}</small>
                      </li>
                    ))}
                  </ul>
                  {entry.source_record_id && (
                    <p className="workspace-footnote">
                      目录记录 {entry.source_record_id}
                    </p>
                  )}
                  {entry.retrieval_details && (
                    <p className="workspace-footnote">
                      BM25 排名 {entry.retrieval_details.bm25_rank ?? "未命中"}{" "}
                      · 字符匹配排名{" "}
                      {entry.retrieval_details.tfidf_rank ?? "未命中"}
                    </p>
                  )}
                </details>
                <Link
                  className="knowledge-research-link"
                  to={`/research?q=${encodeURIComponent("请基于来源解释：" + entry.title)}`}
                >
                  带入 AI 研究 <ArrowUpRight size={14} />
                </Link>
              </div>
            </article>
          ))}
        </div>
      )}
      {!loading && total > 12 && (
        <div className="catalog-pagination">
          <button
            className="action-secondary"
            disabled={page === 0}
            onClick={() => change("page", String(page - 1))}
          >
            上一页
          </button>
          <span>
            第 {page + 1} / {Math.ceil(total / 12)} 页
          </span>
          <button
            className="action-secondary"
            disabled={(page + 1) * 12 >= total}
            onClick={() => change("page", String(page + 1))}
          >
            下一页
          </button>
        </div>
      )}
      <aside className="knowledge-boundary">
        <strong>知道资料从哪里来，也知道它不能说明什么。</strong>
        <p>
          官方与平台条目是简要转述；社区目录是静态属性快照，均不代表实时价格。检索仅使用关键词和字符匹配，无需向量模型。来源核验不等于独立事实认证，规则仍可能更新。
        </p>
        {stats && (
          <details>
            <summary>查看 {stats.source_count} 个来源与版本</summary>
            <p className="workspace-footnote">
              语料 SHA-256：{stats.corpus_sha256}
            </p>
            <ul>
              {stats.sources.map((s) => (
                <li key={s.id}>
                  <a href={s.url} target="_blank" rel="noreferrer">
                    {s.title} ↗
                  </a>
                  <span>{s.entries.toLocaleString()} 条</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </aside>
    </div>
  );
}
