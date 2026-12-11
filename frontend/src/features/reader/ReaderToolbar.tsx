import { ArrowLeft, FileDown, RotateCcw, Send } from "lucide-react";
import { Link } from "react-router-dom";

import type { Translation } from "../../api/types";
import { translationExportUrl } from "../../api/client";
import { StatusBadge } from "../../components/StatusBadge";

export type ReaderMode = "overview" | "split" | "source" | "translated";

interface ReaderToolbarProps {
  paper: Translation;
  mode: ReaderMode;
  onModeChange: (mode: ReaderMode) => void;
  onRetry: () => void;
  retrying: boolean;
  onPublish: () => void;
}

const MODES: Array<{ value: ReaderMode; label: string }> = [
  { value: "overview", label: "总结" },
  { value: "split", label: "并排" },
  { value: "source", label: "原文" },
  { value: "translated", label: "译文" },
];

export function ReaderToolbar({
  paper,
  mode,
  onModeChange,
  onRetry,
  retrying,
  onPublish,
}: ReaderToolbarProps) {
  return (
    <div className="reader-toolbar">
      <div className="reader-identity">
        <Link to="/" className="back-link" aria-label="返回论文库">
          <ArrowLeft size={18} />
        </Link>
        <div>
          <h1>{paper.title}</h1>
          <div className="reader-subtitle">
            <StatusBadge status={paper.status} queuePosition={paper.queue_position} />
            <span>译为 {paper.target_language_name_zh}</span>
          </div>
        </div>
      </div>
      <div className="reader-actions">
        <div className="mode-switch" role="group" aria-label="阅读模式">
          {MODES.map((item) => (
            <button
              key={item.value}
              type="button"
              className={mode === item.value ? "active" : ""}
              onClick={() => onModeChange(item.value)}
            >
              {item.label}
            </button>
          ))}
        </div>
        {paper.status === "failed" && (
          <button className="toolbar-button" type="button" onClick={onRetry} disabled={retrying}>
            <RotateCcw size={16} />
            重试翻译
          </button>
        )}
        {paper.status === "completed" && (
          <>
            <button className="toolbar-button" type="button" onClick={onPublish}>
              <Send size={16} />
              发布到 CSDN
            </button>
            <a
              className="toolbar-button primary"
              href={translationExportUrl(paper.id)}
              download
            >
              <FileDown size={16} />
              导出 Markdown
            </a>
          </>
        )}
      </div>
    </div>
  );
}
