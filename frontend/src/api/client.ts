import type {
  CreateTranslationInput,
  CsdnCheckResult,
  CsdnConfig,
  Language,
  LibraryNode,
  ModelApiConfigInput,
  ModelApiTestResult,
  Overview,
  OverviewConfig,
  OverviewPlan,
  PublishInput,
  PublishRecord,
  Translation,
  TranslationFilters,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    let message = `请求失败 (${response.status})`;
    try {
      const data = (await response.json()) as {
        detail?: string | { message?: string };
      };
      if (typeof data.detail === "string") {
        message = data.detail;
      } else if (data.detail?.message) {
        message = data.detail.message;
      }
    } catch {
      // Keep the status-based fallback when the server does not return JSON.
    }
    throw new ApiError(message, response.status);
  }
  return response.json() as Promise<T>;
}

export function listLanguages(): Promise<Language[]> {
  return request<Language[]>("/api/languages");
}

export function listNodes(): Promise<LibraryNode[]> {
  return request<LibraryNode[]>("/api/nodes");
}

export function createNode(name: string): Promise<LibraryNode> {
  return request<LibraryNode>("/api/nodes", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ name }),
  });
}

export function renameNode(id: string, name: string): Promise<LibraryNode> {
  return request<LibraryNode>(`/api/nodes/${id}`, {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ name }),
  });
}

export async function deleteNode(id: string): Promise<void> {
  const response = await fetch(`/api/nodes/${id}`, { method: "DELETE" });
  if (!response.ok) {
    throw new ApiError("删除节点失败", response.status);
  }
}

export function listTranslations(filters: TranslationFilters = {}): Promise<Translation[]> {
  const params = new URLSearchParams();
  if (filters.nodeId) params.set("node_id", filters.nodeId);
  if (filters.uncategorized) params.set("uncategorized", "true");
  if (filters.search) params.set("search", filters.search);
  const suffix = params.size ? `?${params}` : "";
  return request<Translation[]>(`/api/translations${suffix}`);
}

export function getTranslation(id: string): Promise<Translation> {
  return request<Translation>(`/api/translations/${id}`);
}

export function createTranslation(input: CreateTranslationInput): Promise<Translation> {
  if (input.source_kind === "upload") {
    const body = new FormData();
    body.set("target_language_code", input.target_language_code);
    body.set("file", input.file);
    if (input.generate_overview) body.set("generate_overview", "true");
    return request<Translation>("/api/translations", {
      method: "POST",
      body,
    });
  }
  return request<Translation>("/api/translations", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function updateTranslation(
  id: string,
  changes: { node_id: string | null },
): Promise<Translation> {
  return request<Translation>(`/api/translations/${id}`, {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(changes),
  });
}

export function retryTranslation(id: string): Promise<Translation> {
  return request<Translation>(`/api/translations/${id}/retry`, {
    method: "POST",
  });
}

export async function deleteTranslation(id: string): Promise<void> {
  const response = await fetch(`/api/translations/${id}`, { method: "DELETE" });
  if (!response.ok) {
    let message = `删除论文失败 (${response.status})`;
    try {
      const data = (await response.json()) as {
        detail?: string | { message?: string };
      };
      if (typeof data.detail === "string") {
        message = data.detail;
      } else if (data.detail?.message) {
        message = data.detail.message;
      }
    } catch {
      // Keep the status-based fallback when the server does not return JSON.
    }
    throw new ApiError(message, response.status);
  }
}

export async function getTranslatedMarkdown(id: string): Promise<string> {
  const response = await fetch(`/api/translations/${id}/translated.md`);
  if (!response.ok) {
    throw new ApiError("译文尚未生成", response.status);
  }
  return response.text();
}

export function translationExportUrl(id: string): string {
  return `/api/translations/${id}/export`;
}

export function getOverviewConfig(): Promise<OverviewConfig> {
  return request<OverviewConfig>("/api/overview/config");
}

export function updateOverviewConfig(input: ModelApiConfigInput): Promise<OverviewConfig> {
  return request<OverviewConfig>("/api/overview/config", {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function testOverviewConfig(input: {
  api_base: string;
  api_key: string;
  model: string;
}): Promise<ModelApiTestResult> {
  return request<ModelApiTestResult>("/api/overview/config/test", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function listProviderModels(apiBase?: string): Promise<string[]> {
  const suffix = apiBase ? `?api_base=${encodeURIComponent(apiBase)}` : "";
  const payload = await request<{ models: string[] }>(
    `/api/overview/config/models${suffix}`,
  );
  return payload.models;
}

export function getOverview(id: string): Promise<Overview> {
  return request<Overview>(`/api/translations/${id}/overview`);
}

export function getOverviewPlan(id: string): Promise<OverviewPlan> {
  return request<OverviewPlan>(`/api/translations/${id}/overview/plan`);
}

export function createOverview(id: string, force = false): Promise<OverviewPlan> {
  return request<OverviewPlan>(`/api/translations/${id}/overview`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ force }),
  });
}

export function regenerateOverviewSection(
  id: string,
  orderIndex: number,
): Promise<OverviewPlan> {
  return request<OverviewPlan>(`/api/translations/${id}/overview/sections/${orderIndex}`, {
    method: "POST",
  });
}

export function overviewMarkdownUrl(id: string): string {
  return `/api/translations/${id}/overview.md`;
}

export function getCsdnConfig(): Promise<CsdnConfig> {
  return request<CsdnConfig>("/api/publish/csdn");
}

export function saveCsdnConfig(input: {
  cookie?: string;
  clear_cookie?: boolean;
  username?: string;
  tags?: string[];
}): Promise<CsdnConfig> {
  return request<CsdnConfig>("/api/publish/csdn", {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function checkCsdnCookie(): Promise<CsdnCheckResult> {
  return request<CsdnCheckResult>("/api/publish/csdn/check", { method: "POST" });
}

export function publishToCsdn(id: string, input: PublishInput): Promise<PublishRecord> {
  return request<PublishRecord>(`/api/translations/${id}/publish/csdn`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function listPublishes(id: string): Promise<PublishRecord[]> {
  return request<PublishRecord[]>(`/api/translations/${id}/publish`);
}
