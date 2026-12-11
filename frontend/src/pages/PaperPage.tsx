import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";

import { getTranslatedMarkdown, getTranslation, retryTranslation } from "../api/client";
import { MarkdownReader } from "../features/reader/MarkdownReader";
import { OverviewReader } from "../features/reader/OverviewReader";
import { PdfReader } from "../features/reader/PdfReader";
import { PublishDialog } from "../features/reader/PublishDialog";
import { ReaderToolbar, type ReaderMode } from "../features/reader/ReaderToolbar";
import { StatusBadge } from "../components/StatusBadge";

function isActive(status: string) {
  return !["completed", "failed"].includes(status);
}

export function PaperPage() {
  const { id } = useParams();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<ReaderMode>("split");
  const [pdfPage, setPdfPage] = useState<number | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const paperQuery = useQuery({
    queryKey: ["translation", id],
    queryFn: () => getTranslation(id!),
    enabled: Boolean(id),
    refetchInterval: (query) =>
      query.state.data && isActive(query.state.data.status) ? 1500 : false,
  });
  const markdownQuery = useQuery({
    queryKey: ["translation-markdown", id],
    queryFn: () => getTranslatedMarkdown(id!),
    enabled: Boolean(id) && paperQuery.data?.status === "completed",
  });
  const retryMutation = useMutation({
    mutationFn: () => retryTranslation(id!),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["translation", id] });
      queryClient.invalidateQueries({ queryKey: ["translations"] });
    },
  });

  if (paperQuery.isLoading) {
    return (
      <div className="reader-loading">
        <LoaderCircle className="spin" size={22} />
        正在载入论文
      </div>
    );
  }

  if (paperQuery.error || !paperQuery.data) {
    return (
      <div className="reader-loading error">
        <strong>无法打开论文</strong>
        <span>{paperQuery.error?.message ?? "论文不存在"}</span>
      </div>
    );
  }

  const paper = paperQuery.data;
  const showOverview = mode === "overview" && paper.status === "completed";
  const showSource = mode !== "translated" && mode !== "overview" && paper.status === "completed";
  const showTranslated = mode !== "source" && mode !== "overview" && paper.status === "completed";

  return (
    <section className="reader-page">
      <ReaderToolbar
        paper={paper}
        mode={mode}
        onModeChange={setMode}
        onRetry={() => retryMutation.mutate()}
        retrying={retryMutation.isPending}
        onPublish={() => setPublishOpen(true)}
      />
      {paper.error_message && <div className="reader-error">{paper.error_message}</div>}
      {paper.status !== "completed" && paper.status !== "failed" && (
        <div className="reader-processing">
          <StatusBadge status={paper.status} queuePosition={paper.queue_position} />
          {paper.status === "queued" ? (
            <span className="reader-queue-note">前面的任务完成后自动开始</span>
          ) : (
            <>
              <strong>{paper.progress}%</strong>
              <div className="reader-progress">
                <span style={{ width: `${paper.progress}%` }} />
              </div>
            </>
          )}
        </div>
      )}
      {paper.status === "completed" && (
        <div className={`reader-panes mode-${mode}`}>
          {showOverview && (
            <OverviewReader
              paperId={paper.id}
              onOpenPage={(page) => {
                setPdfPage(page);
                setMode("split");
              }}
            />
          )}
          {showSource && <PdfReader paperId={paper.id} page={pdfPage} />}
          {showTranslated &&
            (markdownQuery.data ? (
              <MarkdownReader markdown={markdownQuery.data} paperId={paper.id} />
            ) : (
              <div className="reader-loading compact">
                <LoaderCircle className="spin" size={20} />
                正在载入译文
              </div>
            ))}
        </div>
      )}
      {publishOpen && (
        <PublishDialog paperId={paper.id} onClose={() => setPublishOpen(false)} />
      )}
    </section>
  );
}
