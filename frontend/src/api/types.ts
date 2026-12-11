export type SourceKind = "url" | "upload" | "local_path";

export type TranslationStatus =
  | "queued"
  | "downloading"
  | "rendering"
  | "layout"
  | "ocr"
  | "translating"
  | "assembling"
  | "completed"
  | "failed";

export interface Language {
  code: string;
  en_name: string;
  zh_name: string;
}

export interface LibraryNode {
  id: string;
  name: string;
  created_at: string;
}

export interface Translation {
  id: string;
  title: string;
  source_kind: SourceKind;
  source_value: string;
  source_pdf_path: string | null;
  target_language_code: string;
  target_language_name_zh: string;
  target_language_name_en: string;
  node_id: string | null;
  status: TranslationStatus;
  progress: number;
  error_message: string | null;
  /** 1-based place in line while queued; null once the job starts. */
  queue_position: number | null;
  overview_headline?: string | null;
  overview_status?: OverviewStatus | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export type OverviewStatus = "pending" | "running" | "completed" | "failed";

export interface OverviewSection {
  order_index: number;
  heading: string;
  role: string;
  page_start: number | null;
  page_end: number | null;
  target_chars: number;
  content_md: string | null;
  quote: string | null;
  status: string;
  error_message: string | null;
}

export interface Overview {
  translation_id: string;
  status: OverviewStatus;
  backend: string;
  model: string;
  prompt_version: number;
  headline: string | null;
  authors: string | null;
  venue: string | null;
  narrative_md: string | null;
  spoken_short: string | null;
  spoken_long: string | null;
  degraded: boolean;
  error_message: string | null;
  call_count: number;
  created_at: string | null;
  completed_at: string | null;
  sections: OverviewSection[];
}

export interface OverviewConfig {
  enabled: boolean;
  backend: string;
  provider_label: string;
  model: string;
  missing: string[];
  api_base: string;
  api_key_set: boolean;
  api_key_hint: string;
  reasoning_effort: string;
  source: string;
}

export interface ModelApiConfigInput {
  api_base: string;
  api_key: string;
  clear_api_key?: boolean;
  model: string;
  reasoning_effort: string;
  max_chars?: number | null;
}

export interface ModelApiTestResult {
  ok: boolean;
  message: string;
  latency_ms: number;
  model: string;
  preview: string;
}

export interface OverviewPlanSection {
  order_index: number;
  heading: string;
  role: string;
  target_chars: number;
  page_start: number | null;
  page_end: number | null;
}

export interface OverviewPlan {
  translation_id: string;
  status: string;
  call_count: number;
  body_chars: number;
  target_chars: number;
  sections: OverviewPlanSection[];
}

export type CreateTranslationInput =
  | {
      source_kind: "url" | "local_path";
      source_value: string;
      target_language_code: string;
      generate_overview?: boolean;
    }
  | {
      source_kind: "upload";
      file: File;
      target_language_code: string;
      generate_overview?: boolean;
    };

export interface TranslationFilters {
  nodeId?: string;
  uncategorized?: boolean;
  search?: string;
}

export interface CsdnConfig {
  configured: boolean;
  username: string;
  tags: string[];
  categories: string;
  cookie_hint: string;
}

export interface CsdnCheckResult {
  ok: boolean;
  username: string;
  recent_titles: string[];
}

export type PublishContent = "translated" | "overview";
export type PublishMode = "draft" | "publish";

export interface PublishInput {
  content: PublishContent;
  mode: PublishMode;
  tags?: string[];
  title?: string;
  description?: string;
  read_type?: "public" | "private";
}

export interface PublishRecord {
  id: string;
  article_id: string;
  url: string;
  content_kind: string;
  mode: string;
  state: string;
  title: string;
  warnings: string[];
  created_at: string;
}
