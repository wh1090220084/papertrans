import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CircleAlert, CircleCheck, LoaderCircle, PlugZap, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import {
  getOverviewConfig,
  listProviderModels,
  testOverviewConfig,
  updateOverviewConfig,
} from "../api/client";

const EFFORT_OPTIONS = [
  { value: "low", label: "低（推荐）" },
  { value: "high", label: "高" },
  { value: "max", label: "最高" },
];

export function ModelApiSettingsPage() {
  const queryClient = useQueryClient();
  const configQuery = useQuery({
    queryKey: ["overview-config"],
    queryFn: getOverviewConfig,
  });

  const [apiBase, setApiBase] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("");
  const [effort, setEffort] = useState("low");
  const [models, setModels] = useState<string[]>([]);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    const config = configQuery.data;
    if (!config) return;
    setApiBase(config.api_base);
    setModel(config.model);
    setEffort(config.reasoning_effort || "low");
    setApiKey("");
  }, [configQuery.data]);

  const save = useMutation({
    mutationFn: (input: { clear?: boolean }) =>
      updateOverviewConfig({
        api_base: apiBase.trim(),
        api_key: input.clear ? "" : apiKey,
        clear_api_key: input.clear,
        model: model.trim(),
        reasoning_effort: effort,
      }),
    onSuccess: (config) => {
      setApiKey("");
      setNotice({
        ok: config.enabled,
        text: config.enabled
          ? "已保存，总结功能现在可用。"
          : "已保存，但还缺必要项，总结仍然关闭。",
      });
      queryClient.invalidateQueries({ queryKey: ["overview-config"] });
    },
    onError: (error: Error) => setNotice({ ok: false, text: error.message }),
  });

  const test = useMutation({
    mutationFn: () =>
      testOverviewConfig({
        api_base: apiBase.trim(),
        api_key: apiKey,
        model: model.trim(),
      }),
    onSuccess: (result) =>
      setNotice({
        ok: result.ok,
        text: result.ok
          ? `连接正常，耗时 ${result.latency_ms} ms，回复「${result.preview}」`
          : result.message,
      }),
    onError: (error: Error) => setNotice({ ok: false, text: error.message }),
  });

  const fetchModels = useMutation({
    mutationFn: () => listProviderModels(apiBase.trim()),
    onSuccess: (items) => {
      setModels(items);
      setNotice({
        ok: true,
        text: items.length ? `接口返回 ${items.length} 个模型。` : "接口没有返回模型列表。",
      });
    },
    onError: (error: Error) => setNotice({ ok: false, text: error.message }),
  });

  const config = configQuery.data;

  return (
    <section className="settings-page">
      <div className="settings-head">
        <Link to="/" className="back-link" aria-label="返回论文库">
          <ArrowLeft size={18} />
        </Link>
        <div>
          <h1>模型接口</h1>
          <p className="settings-lead">
            论文总结需要调用一个大模型接口。这里不填，总结就一直是关闭的，
            也不会有任何内容被发送出去。
          </p>
        </div>
      </div>

      {configQuery.isLoading && (
        <div className="list-state">
          <LoaderCircle className="spin" size={20} />
          正在读取配置
        </div>
      )}

      {config && (
        <form
          className="settings-form"
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate({});
          }}
        >
          <label className="settings-field">
            <span>接口地址</span>
            <input
              type="url"
              value={apiBase}
              onChange={(event) => setApiBase(event.target.value)}
              placeholder="https://api.deepseek.com"
              spellCheck={false}
            />
            <small>OpenAI 兼容的 chat-completions 接口，带不带 /v1 都可以。</small>
          </label>

          <label className="settings-field">
            <span>
              密钥
              {config.api_key_set && (
                <em className="settings-saved">已保存 {config.api_key_hint}</em>
              )}
            </span>
            <input
              type="password"
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              placeholder={config.api_key_set ? "留空则保持已保存的密钥" : "sk-…"}
              autoComplete="off"
              spellCheck={false}
            />
            <small>
              密钥只存在本机数据库里，接口不会把它回传；页面上只显示末四位。
            </small>
          </label>

          <label className="settings-field">
            <span>模型</span>
            <div className="settings-inline">
              <input
                value={model}
                onChange={(event) => setModel(event.target.value)}
                placeholder="deepseek-flash"
                spellCheck={false}
                list="provider-models"
              />
              <button
                type="button"
                className="toolbar-button"
                onClick={() => fetchModels.mutate()}
                disabled={fetchModels.isPending || !apiBase.trim()}
              >
                {fetchModels.isPending ? (
                  <LoaderCircle className="spin" size={15} />
                ) : (
                  <PlugZap size={15} />
                )}
                拉取列表
              </button>
            </div>
            <datalist id="provider-models">
              {models.map((item) => (
                <option key={item} value={item} />
              ))}
            </datalist>
            <small>拉取列表用的是已保存的密钥，先保存再拉取更省事。</small>
          </label>

          <label className="settings-field">
            <span>思考强度</span>
            <select value={effort} onChange={(event) => setEffort(event.target.value)}>
              {EFFORT_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <small>
              写导读不需要深度推理。调高会更慢、更贵，还可能把输出额度耗在思考上。
            </small>
          </label>

          <div className="settings-actions">
            <button type="submit" className="toolbar-button primary" disabled={save.isPending}>
              {save.isPending ? <LoaderCircle className="spin" size={16} /> : <Save size={16} />}
              保存
            </button>
            <button
              type="button"
              className="toolbar-button"
              onClick={() => test.mutate()}
              disabled={test.isPending}
            >
              {test.isPending ? <LoaderCircle className="spin" size={15} /> : <PlugZap size={15} />}
              测试连接
            </button>
            {config.api_key_set && (
              <button
                type="button"
                className="settings-danger"
                onClick={() => save.mutate({ clear: true })}
                disabled={save.isPending}
              >
                清除密钥
              </button>
            )}
          </div>

          {notice && (
            <p className={`settings-notice ${notice.ok ? "ok" : "bad"}`}>
              {notice.ok ? <CircleCheck size={16} /> : <CircleAlert size={16} />}
              {notice.text}
            </p>
          )}

          <dl className="settings-facts">
            <div>
              <dt>当前状态</dt>
              <dd>{config.enabled ? "已启用" : "未启用"}</dd>
            </div>
            <div>
              <dt>配置来源</dt>
              <dd>{config.source === "ui" ? "界面保存" : "环境变量"}</dd>
            </div>
            {config.provider_label && (
              <div>
                <dt>接口域名</dt>
                <dd>{config.provider_label}</dd>
              </div>
            )}
          </dl>

          <p className="settings-footnote">
            只有你点击「生成总结」时，那篇论文的正文才会发送到上面的接口；
            翻译过程始终在本机完成。密钥以明文保存在 <code>data/papertrans.db</code>，
            这台机器上的其他程序读得到它。
          </p>
        </form>
      )}
    </section>
  );
}
