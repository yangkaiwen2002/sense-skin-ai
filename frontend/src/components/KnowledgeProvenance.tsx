export const sourceLabels: Record<string, string> = {
  official: "官方说明",
  platform: "平台说明",
  community: "社区目录",
  editorial: "研究方法",
  unknown: "来源未核验",
};
export const evidenceLabels: Record<string, string> = {
  reviewed: "已对照原文",
  snapshot: "版本快照 · 非官方核验",
  methodology: "方法说明 · 非市场事实",
  conflicting: "来源存在冲突",
  unverified: "尚未核验",
};
export interface KnowledgeMetadata {
  source_type?: string;
  evidence_status?: string;
  reviewed_at?: string | null;
  review_due?: boolean;
  sources?: { id: string; title: string; url: string; publisher: string }[];
}
export default function KnowledgeProvenance({
  data,
}: {
  data: KnowledgeMetadata;
}) {
  return (
    <div className="knowledge-provenance">
      <span
        className={`source-badge ${data.source_type === "official" ? "source-observed" : "source-demo"}`}
      >
        {sourceLabels[data.source_type || "unknown"]}
      </span>
      <span>{evidenceLabels[data.evidence_status || "unverified"]}</span>
      {data.reviewed_at && <span>核验 {data.reviewed_at}</span>}
      {data.review_due && (
        <span className="knowledge-review-due">需重新核验</span>
      )}
    </div>
  );
}
