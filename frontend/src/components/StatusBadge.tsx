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

export function StatusBadge({
  status,
  queuePosition,
}: {
  status: TranslationStatus;
  queuePosition?: number | null;
}) {
  // Only one job runs at a time, so a queued paper's place in line is the
  // most useful thing to show next to its status.
  const label =
    status === "queued" && queuePosition
      ? `${LABELS[status]} · 第 ${queuePosition} 位`
      : LABELS[status];
  return (
    <span className={`status-badge status-${status}`}>
      <span className="status-dot" aria-hidden="true" />
      {label}
    </span>
  );
}
