import { ArrowLeft } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";

import { CsdnSection } from "../features/settings/CsdnSection";
import { ModelApiSection } from "../features/settings/ModelApiSection";

const TABS = [
  { value: "model", label: "模型接口", hint: "论文总结用的大模型" },
  { value: "csdn", label: "CSDN 发布", hint: "把译文发到 CSDN 的登录态" },
];

export function SettingsPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "csdn" ? "csdn" : "model";

  return (
    <section className="settings-page">
      <div className="settings-head">
        <Link to="/" className="back-link" aria-label="返回论文库">
          <ArrowLeft size={18} />
        </Link>
        <div>
          <h1>设置</h1>
          <p className="settings-lead">
            这里的配置只保存在本机 <code>data/papertrans.db</code>，不会上传到任何第三方。
          </p>
        </div>
      </div>

      <div className="settings-tabs" role="tablist" aria-label="设置分类">
        {TABS.map((item) => (
          <button
            key={item.value}
            type="button"
            role="tab"
            aria-selected={tab === item.value}
            className={tab === item.value ? "settings-tab active" : "settings-tab"}
            onClick={() => setParams(item.value === "model" ? {} : { tab: item.value })}
          >
            <strong>{item.label}</strong>
            <span>{item.hint}</span>
          </button>
        ))}
      </div>

      {tab === "model" ? <ModelApiSection /> : <CsdnSection />}
    </section>
  );
}
