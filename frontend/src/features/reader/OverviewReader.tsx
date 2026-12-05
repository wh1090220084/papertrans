import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, FileText, LoaderCircle, RefreshCw, Sparkles } from "lucide-react";
import ReactMarkdown from "react-markdown";
import { Link } from "react-router-dom";
import remarkGfm from "remark-gfm";

import {
  ApiError,
  createOverview,
  getOverview,
  getOverviewConfig,
  getOverviewPlan,
  regenerateOverviewSection,
} from "../../api/client";
import type { Overview } from "../../api/types";

interface OverviewReaderProps {
  paperId: string;
  onOpenPage: (page: number) => void;
}

function pageLabel(start: number | null, end: number | null) {
  if (start === null) return null;
  if (end === null || end === start) return `原文第 ${start} 页`;
  return `原文第 ${start}–${end} 页`;
}

function EnablementPanel() {
  return (
    <div className="overview-panel">
      <FileText size={22} />
      <h2>总结功能还没开启</h2>
      <p>
        总结需要调用一个模型接口。没配置之前，这里不会发出任何请求，论文正文也不会离开本机。
      </p>
      <Link className="toolbar-button primary" to="/settings/model-api">
        去配置模型接口
      </Link>
      <p className="overview-muted">
        左下角「模型接口」也是同一个入口。
      </p>
    </div>
  );
}

function Document({
  overview,
  paperId,
  onOpenPage,
}: {
  overview: Overview;
  paperId: string;
  onOpenPage: (page: number) => void;
}) {
  const queryClient = useQueryClient();
  const regenerate = useMutation({
    mutationFn: (orderIndex: number) => regenerateOverviewSection(paperId, orderIndex),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["overview", paperId] });
    },
  });

  return (
    <div className="overview-reader" data-testid="overview-reader">
      <aside className="overview-rail" aria-label="总结目录">
        <div className="overview-rail-title">目录</div>
        {overview.sections.map((section) => (
          <a key={section.order_index} href={`#overview-${section.order_index}`}>
            {section.heading}
          </a>
        ))}
      </aside>
      <article className="overview-body">
        {overview.headline && <p className="overview-headline">{overview.headline}</p>}
        {overview.narrative_md ? (
          <div className="overview-narrative">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{overview.narrative_md}</ReactMarkdown>
          </div>
        ) : (
          <p className="overview-muted">总述没有生成成功，下面的分节导读仍然可用。</p>
        )}

        {overview.sections.map((section) => {
          const label = pageLabel(section.page_start, section.page_end);
          return (
            <section
              className="overview-section"
              key={section.order_index}
              id={`overview-${section.order_index}`}
            >
              <h2>{section.heading}</h2>
              {section.content_md ? (
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{section.content_md}</ReactMarkdown>
              ) : (
                <p className="overview-muted">
                  这一节没有生成成功
                  {section.error_message ? `：${section.error_message}` : "。"}
                </p>
              )}
              {section.quote && (
                <blockquote className="overview-quote">“{section.quote}”</blockquote>
              )}
              <div className="overview-section-foot">
                {section.page_start !== null && (
                  <button
                    type="button"
                    className="overview-link"
                    onClick={() => onOpenPage(section.page_start as number)}
                  >
                    {label}
                  </button>
                )}
                {section.status === "unanchored" && (
                  <span className="overview-tag" title="没能从原文中找到引文，建议核对">
                    引文未核验
                  </span>
                )}
                <button
                  type="button"
                  className="overview-link"
                  disabled={regenerate.isPending}
                  onClick={() => regenerate.mutate(section.order_index)}
                >
                  重新生成这一节
                </button>
              </div>
            </section>
          );
        })}

        {(overview.spoken_short || overview.spoken_long) && (
          <details className="overview-spoken">
            <summary>汇报速用</summary>
            {overview.spoken_short && (
              <>
                <h3>30 秒</h3>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{overview.spoken_short}</ReactMarkdown>
              </>
            )}
            {overview.spoken_long && (
              <>
                <h3>3 分钟</h3>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{overview.spoken_long}</ReactMarkdown>
              </>
            )}
          </details>
        )}

        <footer className="overview-footer">
          {overview.model || "未知模型"} · 提示 v{overview.prompt_version} ·{" "}
          {overview.completed_at
            ? new Intl.DateTimeFormat("zh-CN", {
                year: "numeric",
                month: "2-digit",
                day: "2-digit",
                hour: "2-digit",
                minute: "2-digit",
              }).format(new Date(overview.completed_at))
            : ""}
          {overview.degraded && " · 部分内容未完整生成"}
        </footer>
      </article>
    </div>
  );
}

export function OverviewReader({ paperId, onOpenPage }: OverviewReaderProps) {
  const queryClient = useQueryClient();
  const configQuery = useQuery({
    queryKey: ["overview-config"],
    queryFn: getOverviewConfig,
    staleTime: 60_000,
  });
  const overviewQuery = useQuery({
    queryKey: ["overview", paperId],
    queryFn: async () => {
      try {
        return await getOverview(paperId);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          return null;
        }
        throw error;
      }
    },
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "pending" || status === "running" ? 1500 : false;
    },
  });
  const enabled = Boolean(configQuery.data?.enabled);
  const planQuery = useQuery({
    queryKey: ["overview-plan", paperId],
    queryFn: () => getOverviewPlan(paperId),
    enabled: enabled && overviewQuery.data === null,
  });
  const start = useMutation({
    mutationFn: (force: boolean) => createOverview(paperId, force),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["overview", paperId] });
      queryClient.invalidateQueries({ queryKey: ["translations"] });
    },
  });

  if (overviewQuery.isLoading || configQuery.isLoading) {
    return (
      <div className="reader-loading compact">
        <LoaderCircle className="spin" size={20} />
        正在载入总结
      </div>
    );
  }

  if (configQuery.data && !configQuery.data.enabled) {
    return <EnablementPanel />;
  }

  const overview = overviewQuery.data;
  const config = configQuery.data;

  if (overview === null) {
    return (
      <div className="overview-panel">
        <Sparkles size={22} />
        <h2>这篇论文还没有总结</h2>
        <p>
          总结按论文章节逐节生成，读完之后能讲清楚这篇论文在解决什么、怎么做、结果如何。
        </p>
        {planQuery.data && (
          <p className="overview-muted">
            共 {planQuery.data.sections.length} 节，预计 {planQuery.data.call_count} 次请求，
            目标约 {planQuery.data.target_chars} 字。
          </p>
        )}
        {config && (
          <p className="overview-disclosure">
            点击后会把这篇文章的正文发送至 {config.provider_label || "已配置的接口"}
            （{config.model}）。
          </p>
        )}
        <button
          type="button"
          className="toolbar-button primary"
          disabled={start.isPending}
          onClick={() => start.mutate(false)}
        >
          {start.isPending ? <LoaderCircle className="spin" size={16} /> : <Sparkles size={16} />}
          生成总结
        </button>
        {start.error && <p className="overview-error">{start.error.message}</p>}
      </div>
    );
  }

  if (overview === undefined) {
    return (
      <div className="reader-loading compact">
        <LoaderCircle className="spin" size={20} />
        正在载入总结
      </div>
    );
  }

  if (overview.status === "failed") {
    return (
      <div className="overview-panel">
        <AlertCircle size={22} />
        <h2>总结没有生成成功</h2>
        <p className="overview-error">{overview.error_message}</p>
        <p className="overview-muted">译文和原文不受影响，随时可以重试。</p>
        <button
          type="button"
          className="toolbar-button primary"
          disabled={start.isPending}
          onClick={() => start.mutate(false)}
        >
          <RefreshCw size={16} />
          重试
        </button>
      </div>
    );
  }

  if (overview.status === "pending" || overview.status === "running") {
    const done = overview.sections.filter((section) => section.content_md).length;
    return (
      <div className="overview-panel">
        <LoaderCircle className="spin" size={22} />
        <h2>正在生成总结</h2>
        <p className="overview-muted">
          已完成 {done} / {overview.sections.length} 节，可以离开这一页，完成后回来即可。
        </p>
      </div>
    );
  }

  return <Document overview={overview} paperId={paperId} onOpenPage={onOpenPage} />;
}
