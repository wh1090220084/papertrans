import { useMutation } from "@tanstack/react-query";
import { FileUp, Link2, LoaderCircle, Plus, Server } from "lucide-react";
import { FormEvent, useState } from "react";

import { createTranslation } from "../../api/client";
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

    let input: CreateTranslationInput;
    if (sourceMode === "upload") {
      if (!file) return;
      input = { source_kind: "upload", file, target_language_code: targetLanguage };
    } else {
      if (!sourceValue.trim()) return;
      input = {
        source_kind: sourceMode,
        source_value: sourceValue.trim(),
        target_language_code: targetLanguage,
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
      {mutation.error && <p className="form-error">{mutation.error.message}</p>}
    </form>
  );
}
