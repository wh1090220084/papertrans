import { ChevronDown, Search } from "lucide-react";
import { useMemo, useRef, useState } from "react";

import type { Language } from "../api/types";

interface LanguageSelectProps {
  languages: Language[];
  value: string;
  onChange: (code: string) => void;
}

export function LanguageSelect({ languages, value, onChange }: LanguageSelectProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const selected = languages.find((language) => language.code === value);
  const inputRef = useRef<HTMLInputElement>(null);

  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase();
    if (!needle) return languages;
    return languages.filter((language) =>
      [language.zh_name, language.en_name, language.code]
        .join(" ")
        .toLocaleLowerCase()
        .includes(needle),
    );
  }, [languages, query]);

  return (
    <div className="language-select">
      <label className="field-label" htmlFor="language-search">
        语言
      </label>
      <div className="language-input-wrap">
        <Search size={15} aria-hidden="true" />
        <input
          ref={inputRef}
          id="language-search"
          role="combobox"
          aria-expanded={open}
          aria-controls="language-options"
          autoComplete="off"
          value={open ? query : selected?.zh_name ?? query}
          placeholder="搜索 102 种语言"
          onFocus={() => {
            setOpen(true);
            setQuery("");
          }}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") setOpen(false);
          }}
        />
        <button
          className="icon-button language-toggle"
          type="button"
          aria-label="展开语言列表"
          onClick={() => {
            setOpen((current) => !current);
            inputRef.current?.focus();
          }}
        >
          <ChevronDown size={16} />
        </button>
      </div>
      {open && (
        <div className="language-options" id="language-options" role="listbox">
          {filtered.length ? (
            filtered.map((language) => (
              <button
                key={language.code}
                type="button"
                role="option"
                aria-selected={language.code === value}
                className={language.code === value ? "selected" : ""}
                onClick={() => {
                  onChange(language.code);
                  setQuery("");
                  setOpen(false);
                }}
              >
                <span>{language.zh_name}</span>
                <small>
                  {language.en_name} · {language.code}
                </small>
              </button>
            ))
          ) : (
            <p className="language-empty">没有匹配的语言</p>
          )}
        </div>
      )}
    </div>
  );
}
