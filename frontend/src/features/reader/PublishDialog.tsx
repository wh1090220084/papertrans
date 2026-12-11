import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, LoaderCircle, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { getCsdnConfig, listPublishes, publishToCsdn } from "../../api/client";
import type { PublishContent, PublishMode, PublishRecord } from "../../api/types";

interface PublishDialogProps {
  paperId: string;
  onClose: () => void;
}

const CONTENT_OPTIONS: Array<{ value: PublishContent; label: string; hint: string }> = [
  { value: "translated", label: "全文译文", hint: "整篇 Markdown，公式保留为 LaTeX" },
  { value: "overview", label: "论文导读", hint: "按章节生成的导读，篇幅短、风险低" },
];

const MODE_OPTIONS: Array<{ value: PublishMode; label: string; hint: string }> = [
  { value: "draft", label: "存草稿", hint: "先去创作中心看一眼，再决定发不发" },
  { value: "publish", label: "公开发布", hint: "立刻可见，接口无法撤回" },
];

export function PublishDialog({ paperId, onClose }: PublishDialogProps) {
  const queryClient = useQueryClient();
  const configQuery = useQuery({ queryKey: ["csdn-config"], queryFn: getCsdnConfig });
  const recordsQuery = useQuery({
    queryKey: ["publishes", paperId],
    queryFn: () => listPublishes(paperId),
  });

  const [tags, setTags] = useState("");
  const [content, setContent] = useState<PublishContent>("translated");
  const [mode, setMode] = useState<PublishMode>("draft");
  const [result, setResult] = useState<PublishRecord | null>(null);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (configQuery.data?.tags?.length) {
      setTags(configQuery.data.tags.join(","));
    }
  }, [configQuery.data]);

  const publishMutation = useMutation({
    mutationFn: () =>
      publishToCsdn(paperId, {
        content,
        mode,
        tags: tags.split(",").map((tag) => tag.trim()).filter(Boolean),
      }),
    onSuccess: (record) => {
      setResult(record);
      setNotice({ ok: true, text: record.state === "draft" ? "已存为草稿" : "已提交发布" });
      queryClient.invalidateQueries({ queryKey: ["publishes", paperId] });
    },
    onError: (error: Error) => setNotice({ ok: false, text: error.message }),
  });

  const configured = configQuery.data?.configured ?? false;
  const busy = publishMutation.isPending;
  const previous = recordsQuery.data?.[0];

  return (
    <div className="dialog-backdrop" role="presentation" onClick={onClose}>
      <div
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-label="发布到 CSDN"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="dialog-head">
          <div>
            <h2>发布到 CSDN</h2>
            <p>译文和公式会原样发送，正文末尾自动附上原文出处与机器翻译声明。</p>
          </div>
          <button className="dialog-close" type="button" onClick={onClose} aria-label="关闭">
            <X size={18} />
          </button>
        </div>

        <div className="dialog-body">
          {!configured && (
            <section className="dialog-setup">
              <h3>还没配置 CSDN 登录态</h3>
              <p>
                发布需要你的 UserToken。它保存在设置页里，配置一次之后所有论文都能用。
              </p>
              <div className="dialog-actions">
                <Link
                  className="toolbar-button primary"
                  to="/settings?tab=csdn"
                  onClick={onClose}
                >
                  去设置里填写
                </Link>
              </div>
            </section>
          )}

          {configured && (
            <>
              <section>
                <h3>发布什么</h3>
                <div className="dialog-options">
                  {CONTENT_OPTIONS.map((option) => (
                    <button
                      key={option.value}
                      type="button"
                      className={content === option.value ? "option active" : "option"}
                      onClick={() => setContent(option.value)}
                    >
                      <strong>{option.label}</strong>
                      <span>{option.hint}</span>
                    </button>
                  ))}
                </div>
              </section>

              <section>
                <h3>怎么发</h3>
                <div className="dialog-options">
                  {MODE_OPTIONS.map((option) => (
                    <button
                      key={option.value}
                      type="button"
                      className={mode === option.value ? "option active" : "option"}
                      onClick={() => setMode(option.value)}
                    >
                      <strong>{option.label}</strong>
                      <span>{option.hint}</span>
                    </button>
                  ))}
                </div>
              </section>

              <label className="dialog-field">
                <span>标签（逗号分隔，最多 5 个）</span>
                <input
                  value={tags}
                  onChange={(event) => setTags(event.target.value)}
                  placeholder="论文翻译,多模态"
                />
              </label>

              <p className="dialog-note">
                账号 {configQuery.data?.username || "未记录"}，Cookie{" "}
                {configQuery.data?.cookie_hint || "未保存"}。插图会自动转存到 CSDN 图床，公式在发送前渲染成
                KaTeX。
              </p>

              {previous && (
                <p className="dialog-note">
                  上次：{previous.title}（{previous.state}）
                  {previous.article_id ? ` · 重新发布会更新同一篇 ${previous.article_id}` : ""}
                </p>
              )}

              <div className="dialog-actions">
                <button
                  className="toolbar-button primary"
                  type="button"
                  onClick={() => publishMutation.mutate()}
                  disabled={busy}
                >
                  {publishMutation.isPending ? <LoaderCircle className="spin" size={14} /> : null}
                  {mode === "draft" ? "存为草稿" : "公开发布"}
                </button>
              </div>
            </>
          )}

          {notice && (
            <p className={`dialog-notice ${notice.ok ? "ok" : "bad"}`}>{notice.text}</p>
          )}

          {result && (
            <div className="dialog-result">
              <span>文章 id {result.article_id}</span>
              <a
                href={`https://editor.csdn.net/md/?articleId=${result.article_id}`}
                target="_blank"
                rel="noreferrer"
              >
                打开编辑器核对 <ExternalLink size={13} />
              </a>
              {result.warnings.map((warning) => (
                <em key={warning}>{warning}</em>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
