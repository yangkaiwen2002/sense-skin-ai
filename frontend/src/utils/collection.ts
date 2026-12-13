export const outcomes: Record<string, string> = {
  ok: "已采集",
  cached: "使用10分钟内缓存",
  unmapped_identity: "尚未映射此商品",
  rate_limited: "来源限流，稍后再试",
  authorization_required: "需要有效授权",
  network_or_response_error: "连接或响应失败",
  no_quote: "暂无有效报价",
  identity_mismatch: "身份不一致，已拒绝入库",
  fetch_failed: "采集失败",
  upstream_unavailable: "来源暂不可用",
  timeout: "连接超时",
};

export function collectionMessage(status: string) {
  return outcomes[status] || "来源暂不可用，请稍后重试";
}
