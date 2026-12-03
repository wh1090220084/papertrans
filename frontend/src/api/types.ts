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
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export type CreateTranslationInput =
  | {
      source_kind: "url" | "local_path";
      source_value: string;
      target_language_code: string;
    }
  | {
      source_kind: "upload";
      file: File;
      target_language_code: string;
    };

export interface TranslationFilters {
  nodeId?: string;
  uncategorized?: boolean;
  search?: string;
}
