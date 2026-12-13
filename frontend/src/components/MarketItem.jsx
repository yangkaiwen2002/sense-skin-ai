import { Link } from "react-router-dom";
import { ArrowsClockwise, Star, Plus, Check } from "@phosphor-icons/react";
import SkinImage from "./SkinImage";
import QuoteSource from "./QuoteSource";
import { formatCNY, formatPercent } from "../utils/formatters";
import { RARITY_COLOR } from "../utils/constants";

export default function MarketItem({
  item,
  saved,
  onSave,
  selected,
  onSelect,
  full,
  busy,
  onCollect,
  from,
}) {
  const provider = item.buff_mapped ? "BUFF" : "Steam";
  const pending = busy === item.id;
  const name = item.item_name || item.skin_name;
  const title = name.replace(/ \([^)]*\)$/, "");
  const state = selected ? "移出对比" : "加入对比";
  const to = "/item/" + item.id;
  const change = item.return_7d;
  return (
    <article
      className={"market-product" + (selected ? " is-selected" : "")}
      style={{ "--rarity": RARITY_COLOR[item.rarity] || "var(--accent)" }}
    >
      <div className="product-visual">
        <Link to={to} state={{ from }} aria-label={"查看行情 " + name}>
          <SkinImage iconUrl={item.icon_url} name={name} />
        </Link>
        <span>{item.exterior || "标准"}</span>
        <button
          type="button"
          className="product-star"
          aria-label={(saved ? "移出自选 " : "加入自选 ") + name}
          aria-pressed={saved}
          onClick={onSave}
        >
          <Star size={18} weight={saved ? "fill" : "regular"} />
        </button>
      </div>
      <div className="product-identity">
        <Link to={to} state={{ from }} title={name}>
          {title}
        </Link>
        <p>
          <span className="product-rarity" />
          {item.rarity || "未分级"}
          <span>·</span>
          {item.weapon_type}
          <span className="product-wear"> · {item.exterior}</span>
        </p>
      </div>
      <div className="product-quote">
        <div>
          <strong className={item.current_price == null ? "no-price" : ""}>
            {item.current_price != null
              ? formatCNY(item.current_price)
              : "暂无报价"}
          </strong>
          {item.platform && <span>{item.platform}</span>}
        </div>
        {change != null ? (
          <span className={change >= 0 ? "chart-positive" : "chart-negative"}>
            7日 {formatPercent(change)}
          </span>
        ) : (
          <span className="no-change">7日 暂无</span>
        )}
      </div>
      <div className="product-source">
        <QuoteSource quote={item} compact />
      </div>
      <div className="product-actions">
        <button
          type="button"
          aria-label={"采集 " + provider + " " + name}
          title={"采集真实 " + provider + " 报价，10 分钟内复用缓存"}
          disabled={!!busy}
          onClick={() => onCollect(provider)}
        >
          <ArrowsClockwise
            size={14}
            className={pending ? "animate-spin" : ""}
          />
          {pending ? "采集中" : "采集 " + provider}
        </button>
        <button
          type="button"
          aria-pressed={selected}
          disabled={full && !selected}
          title={full && !selected ? "最多同时比较3件" : state}
          aria-label={state + " " + name}
          onClick={onSelect}
        >
          {selected ? <Check size={14} weight="bold" /> : <Plus size={14} />}
          {selected ? "已选" : "对比"}
        </button>
      </div>
    </article>
  );
}
