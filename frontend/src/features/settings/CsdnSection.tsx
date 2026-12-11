import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, LoaderCircle, PlugZap, Save } from "lucide-react";
import { useEffect, useState } from "react";

import { checkCsdnCookie, getCsdnConfig, saveCsdnConfig } from "../../api/client";

export function CsdnSection() {
  const queryClient = useQueryClient();
  const configQuery = useQuery({ queryKey: ["csdn-config"], queryFn: getCsdnConfig });

  const [token, setToken] = useState("");
  const [account, setAccount] = useState("");
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    const config = configQuery.data;
    if (!config) return;
    setAccount(config.username);
    setToken("");
  }, [configQuery.data]);

  const save = useMutation({
    mutationFn: async () => {
      // CSDN 只校验 UserToken；UserName 仅用于拼文章链接，所以可以留空。
      const parts = [`UserToken=${token.trim()}`];
      if (account.trim()) {
        parts.push(`UserName=${account.trim()}`);
      }
      await saveCsdnConfig({
        cookie: parts.join("; "),
        username: account.trim(),
      });
      return checkCsdnCookie();
    },
    onSuccess: (check) => {
      setToken("");
      setNotice({
        ok: true,
        text: `已保存，登录态有效。最近文章 ${check.recent_titles.length} 篇。`,
      });
      queryClient.invalidateQueries({ queryKey: ["csdn-config"] });
    },
    onError: (error: Error) => setNotice({ ok: false, text: error.message }),
  });

  const verify = useMutation({
    mutationFn: checkCsdnCookie,
    onSuccess: (check) =>
      setNotice({ ok: true, text: `登录态有效，最近文章 ${check.recent_titles.length} 篇。` }),
    onError: (error: Error) => setNotice({ ok: false, text: error.message }),
  });

  const clear = useMutation({
    mutationFn: () => saveCsdnConfig({ clear_cookie: true }),
    onSuccess: () => {
      setNotice({ ok: true, text: "已清除，发布功能回到未配置状态。" });
      queryClient.invalidateQueries({ queryKey: ["csdn-config"] });
    },
    onError: (error: Error) => setNotice({ ok: false, text: error.message }),
  });

  const config = configQuery.data;

  if (configQuery.isLoading) {
    return (
      <div className="list-state">
        <LoaderCircle className="spin" size={20} />
        正在读取配置
      </div>
    );
  }

  if (!config) {
    return null;
  }

  const busy = save.isPending || verify.isPending || clear.isPending;

  return (
    <form
      className="settings-form"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      <p className="settings-section-lead">
        发布到 CSDN 需要你的登录态。Cookie 只存在本机，页面不回显，也不会上传到任何第三方。
      </p>

      <label className="settings-field">
        <span>UserToken</span>
        <input
          aria-label="UserToken"
          value={token}
          onChange={(event) => setToken(event.target.value)}
          placeholder={config.cookie_hint || "按下面的路径复制"}
          autoComplete="off"
          spellCheck={false}
        />
        <small>
          F12 → <code>Application</code> → <code>Cookies</code> →{" "}
          <code>https://editor.csdn.net</code>，复制 <code>UserToken</code> 的 Value。
          已有的不会显示，留空保存表示沿用。
        </small>
      </label>

      <label className="settings-field">
        <span>UserName</span>
        <input
          aria-label="UserName"
          value={account}
          onChange={(event) => setAccount(event.target.value)}
          placeholder="hhhhhhhhhhwwwwwwwwww"
          autoComplete="off"
          spellCheck={false}
        />
        <small>只用来拼文章地址，可以留空。</small>
      </label>

      <div className="settings-actions">
        <button
          type="submit"
          className="toolbar-button primary"
          disabled={busy || (!token.trim() && !config.configured)}
        >
          {save.isPending ? <LoaderCircle className="spin" size={16} /> : <Save size={16} />}
          保存并验证
        </button>
        <button
          type="button"
          className="toolbar-button"
          onClick={() => verify.mutate()}
          disabled={busy || !config.configured}
        >
          {verify.isPending ? <LoaderCircle className="spin" size={15} /> : <PlugZap size={15} />}
          测试连接
        </button>
        {config.configured && (
          <button
            type="button"
            className="settings-danger"
            onClick={() => clear.mutate()}
            disabled={busy}
          >
            清除 Cookie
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
          <dd>{config.configured ? "已配置" : "未配置"}</dd>
        </div>
        <div>
          <dt>登录态</dt>
          <dd>{config.cookie_hint || "未保存"}</dd>
        </div>
        {config.username && (
          <div>
            <dt>账号</dt>
            <dd>{config.username}</dd>
          </div>
        )}
      </dl>

      <p className="settings-footnote">
        这里走的是 CSDN 创作中心的非公开接口，Cookie 过期或 CSDN 改版都可能让它失效。
        译文会附带原文出处和机器翻译声明；整篇译文属于演绎作品，公开前请确认原论文的许可。
      </p>
    </form>
  );
}
