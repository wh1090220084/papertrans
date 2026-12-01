import type { TranslationStatus } from "../api/types";

const LABELS: Record<TranslationStatus, string> = {
  queued: "排队中",
  downloading: "下载中",
  rendering: "解析 PDF",
  layout: "识别版面",
  ocr: "识别文字",
  translating: "翻译中",
  assembling: "生成 Markdown",
  completed: "已完成",
  failed: "失败",
};

export function StatusBadge({ status }: { status: TranslationStatus }) {
  return (
    <span className={`status-badge status-${status}`}>
      <span className="status-dot" aria-hidden="true" />
      {LABELS[status]}
    </span>
  );
}
