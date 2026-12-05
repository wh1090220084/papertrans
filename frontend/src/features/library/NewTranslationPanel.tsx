import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, FileUp, Link2, LoaderCircle, Plus, Server, Sparkles } from "lucide-react";
import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";

import { createTranslation, getOverviewConfig } from "../../api/client";
import type { CreateTranslationInput, Language, Translation } from "../../api/types";
import { LanguageSelect } from "../../components/LanguageSelect";

type SourceMode = "url" | "upload" | "local_path";

interface NewTranslationPanelProps {
  languages: Language[];
  onCreated: (translation: Translation) => void;
}

const SOURCE_MODES: Array<{
  value: SourceMode;
  label: string;
  icon: typeof Link2;
}> = [
  { value: "url", label: "论文链接", icon: Link2 },
  { value: "upload", label: "上传 PDF", icon: FileUp },
  { value: "local_path", label: "本机路径", icon: Server },
];

export function NewTranslationPanel({ languages, onCreated }: NewTranslationPanelProps) {
  const [sourceMode, setSourceMode] = useState<SourceMode>("url");
  const [sourceValue, setSourceValue] = useState("");
  const [targetLanguage, setTargetLanguage] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [wantOverview, setWantOverview] = useState(false);
  const configQuery = useQuery({
    queryKey: ["overview-config"],
    queryFn: getOverviewConfig,
    staleTime: 60_000,
  });
  const overviewAvailable = Boolean(configQuery.data?.enabled);

  const mutation = useMutation({
    mutationFn: createTranslation,
    onSuccess: (translation) => {
      setSourceValue("");
      setFile(null);
      setTargetLanguage("");
      onCreated(translation);
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!targetLanguage) return;
    const generateOverview = wantOverview && overviewAvailable;

    let input: CreateTranslationInput;
    if (sourceMode === "upload") {
      if (!file) return;
      input = {
        source_kind: "upload",
        file,
        target_language_code: targetLanguage,
        generate_overview: generateOverview,
      };
    } else {
      if (!sourceValue.trim()) return;
      input = {
        source_kind: sourceMode,
        source_value: sourceValue.trim(),
        target_language_code: targetLanguage,
        generate_overview: generateOverview,
      };
    }
    mutation.mutate(input);
  };

  return (
    <form className="new-translation" onSubmit={submit}>
      <div className="source-mode-tabs" aria-label="论文来源">
        {SOURCE_MODES.map(({ value, label, icon: Icon }) => (
          <button
            key={value}
            type="button"
            className={sourceMode === value ? "active" : ""}
            onClick={() => setSourceMode(value)}
          >
            <Icon size={15} />
            {label}
          </button>
        ))}
      </div>

      <div className="new-translation-fields">
        {sourceMode === "upload" ? (
          <div className="form-field file-field">
            <label className="field-label" htmlFor="paper-file">
              PDF 文件
            </label>
            <label className="file-picker" htmlFor="paper-file">
              <FileUp size={17} />
              <span>{file?.name ?? "选择本地 PDF"}</span>
              <input
                id="paper-file"
                type="file"
                accept="application/pdf,.pdf"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </label>
          </div>
        ) : (
          <div className="form-field">
            <label className="field-label" htmlFor="paper-source">
              {sourceMode === "url" ? "论文链接" : "本机路径"}
            </label>
            <input
              id="paper-source"
              value={sourceValue}
              onChange={(event) => setSourceValue(event.target.value)}
              placeholder={
                sourceMode === "url"
                  ? "https://arxiv.org/abs/..."
                  : "E:\\papers\\paper.pdf"
              }
            />
          </div>
        )}

        <LanguageSelect
          languages={languages}
          value={targetLanguage}
          onChange={setTargetLanguage}
        />

        <div className="create-actions">
          <button
            type="button"
            role="switch"
            aria-checked={wantOverview && overviewAvailable}
            className={`overview-pill${wantOverview && overviewAvailable ? " on" : ""}`}
            disabled={!overviewAvailable || mutation.isPending}
            onClick={() => setWantOverview((current) => !current)}
          >
            {wantOverview && overviewAvailable ? (
              <Check size={14} strokeWidth={2.6} />
            ) : (
              <Sparkles size={14} />
            )}
            <span>同时生成总结</span>
          </button>
          {!overviewAvailable && (
            <p className="overview-toggle-hint">
              需先 <Link to="/settings/model-api">配置模型接口</Link>
            </p>
          )}

          <button
            className="primary-button create-translation-button"
            type="submit"
            disabled={
              mutation.isPending ||
              !targetLanguage ||
              (sourceMode === "upload" ? !file : !sourceValue.trim())
            }
          >
            {mutation.isPending ? (
              <LoaderCircle className="spin" size={17} />
            ) : (
              <Plus size={17} />
            )}
            开始翻译
          </button>
        </div>
      </div>
      {mutation.error && <p className="form-error">{mutation.error.message}</p>}
    </form>
  );
}
