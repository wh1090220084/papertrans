import { ArrowUpRight, Folder, LoaderCircle, Trash2 } from "lucide-react";
import { Link } from "react-router-dom";

import type { LibraryNode, Translation } from "../../api/types";
import { StatusBadge } from "../../components/StatusBadge";

const ACTIVE_STATUSES = new Set([
  "queued",
  "downloading",
  "rendering",
  "layout",
  "ocr",
  "translating",
  "assembling",
]);

interface PaperListProps {
  papers: Translation[];
  nodes: LibraryNode[];
  loading: boolean;
  onDelete: (paper: Translation) => void;
  deletingPaperId: string | null;
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

export function PaperList({
  papers,
  nodes,
  loading,
  onDelete,
  deletingPaperId,
}: PaperListProps) {
  const nodeNames = new Map(nodes.map((node) => [node.id, node.name]));

  if (loading) {
    return (
      <div className="list-state">
        <LoaderCircle className="spin" size={20} />
        正在载入论文
      </div>
    );
  }

  if (!papers.length) {
    return (
      <div className="list-state empty">
        <strong>这里还没有论文</strong>
        <span>输入论文链接或上传 PDF，开始第一次翻译。</span>
      </div>
    );
  }

  return (
    <div className="paper-list" role="list">
      {papers.map((paper) => {
        const dragging = ACTIVE_STATUSES.has(paper.status);
        const deletable =
          paper.status === "completed" ||
          paper.status === "failed" ||
          paper.status === "queued";
        const cancelling = paper.status === "queued";
        const deleting = deletingPaperId === paper.id;
        return (
          <article
            className="paper-row"
            key={paper.id}
            role="listitem"
            draggable
            onDragStart={(event) => {
              event.dataTransfer.effectAllowed = "move";
              event.dataTransfer.setData("text/plain", paper.id);
            }}
          >
            <div className="paper-main">
              <Link to={`/papers/${paper.id}`} className="paper-title">
                {paper.title}
                <ArrowUpRight size={15} />
              </Link>
              <div className="paper-meta">
                <span>{paper.target_language_name_zh}</span>
                <span className="meta-separator" />
                <span className="paper-node">
                  <Folder size={13} />
                  {paper.node_id ? nodeNames.get(paper.node_id) ?? "节点" : "未归类"}
                </span>
                <span className="meta-separator" />
                <span>{formatDate(paper.created_at)}</span>
              </div>
              {paper.overview_headline && (
                <p className="paper-headline">{paper.overview_headline}</p>
              )}
              {paper.error_message && <p className="paper-error">{paper.error_message}</p>}
            </div>
            <div className="paper-state">
              <div className="paper-status-line">
                <StatusBadge status={paper.status} queuePosition={paper.queue_position} />
                {deletable && (
                  <button
                    className="paper-delete"
                    type="button"
                    title={cancelling ? "取消排队" : "删除论文"}
                    aria-label={`${cancelling ? "取消排队" : "删除论文"} ${paper.title}`}
                    disabled={deleting}
                    onClick={() => onDelete(paper)}
                  >
                    {deleting ? (
                      <LoaderCircle className="spin" size={15} />
                    ) : (
                      <Trash2 size={15} />
                    )}
                  </button>
                )}
              </div>
              {dragging && (
                <div
                  className="progress-track"
                  role="progressbar"
                  aria-valuenow={paper.progress}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <span style={{ width: `${paper.progress}%` }} />
                </div>
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}
