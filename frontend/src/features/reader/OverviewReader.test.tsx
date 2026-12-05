import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import * as api from "../../api/client";
import { OverviewReader } from "./OverviewReader";

vi.mock("../../api/client", () => {
  class ApiError extends Error {
    status: number;

    constructor(message: string, status: number) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
  }
  return {
    ApiError,
    getOverviewConfig: vi.fn(),
    getOverview: vi.fn(),
    getOverviewPlan: vi.fn(),
    createOverview: vi.fn(),
    regenerateOverviewSection: vi.fn(),
  };
});

const config = {
  enabled: true,
  backend: "api",
  provider_label: "api.example.com",
  model: "guide-model",
  missing: [],
  api_base: "https://api.example.com",
  api_key_set: true,
  api_key_hint: "…1234",
  reasoning_effort: "low",
  source: "ui",
};

const completed = {
  translation_id: "paper-id",
  status: "completed" as const,
  backend: "api",
  model: "guide-model",
  prompt_version: 1,
  headline: "这篇论文要解决脑体错配。",
  authors: "Jane Doe",
  venue: "原文未标注",
  narrative_md: "总述正文。",
  spoken_short: "三十秒版本。",
  spoken_long: "三分钟版本。",
  degraded: false,
  error_message: null,
  call_count: 9,
  created_at: "2026-12-05T00:00:00Z",
  completed_at: "2026-12-05T01:00:00Z",
  sections: [
    {
      order_index: 0,
      heading: "3 Method",
      role: "method",
      page_start: 3,
      page_end: 5,
      target_chars: 900,
      content_md: "方法导读正文。",
      quote: "The authors describe what the step does",
      status: "completed",
      error_message: null,
    },
  ],
};

function renderReader(onOpenPage = vi.fn()) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <OverviewReader paperId="paper-id" onOpenPage={onOpenPage} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return onOpenPage;
}

test("points at the settings page instead of offering a dead button", async () => {
  vi.mocked(api.getOverviewConfig).mockResolvedValue({
    ...config,
    enabled: false,
    backend: "off",
    provider_label: "",
    model: "",
    api_base: "",
    api_key_set: false,
    api_key_hint: "",
    source: "env",
    missing: ["PAPERTRANS_OVERVIEW_API_KEY"],
  });
  vi.mocked(api.getOverview).mockRejectedValue(new api.ApiError("missing", 404));

  renderReader();

  expect(await screen.findByText("总结功能还没开启")).toBeInTheDocument();
  const link = screen.getByRole("link", { name: "去配置模型接口" });
  expect(link).toHaveAttribute("href", "/settings/model-api");
  expect(screen.queryByText("生成总结")).not.toBeInTheDocument();
});

test("shows the disclosure and the call estimate before sending anything", async () => {
  vi.mocked(api.getOverviewConfig).mockResolvedValue(config);
  vi.mocked(api.getOverview).mockRejectedValue(new api.ApiError("missing", 404));
  vi.mocked(api.getOverviewPlan).mockResolvedValue({
    translation_id: "paper-id",
    status: "pending",
    call_count: 9,
    body_chars: 35_154,
    target_chars: 4_610,
    sections: [],
  });

  renderReader();

  expect(await screen.findByText("生成总结")).toBeInTheDocument();
  expect(await screen.findByText(/预计 9 次请求/)).toBeInTheDocument();
  expect(screen.getByText(/api\.example\.com/)).toBeInTheDocument();
});

test("renders the guide and jumps to the page of a section", async () => {
  vi.mocked(api.getOverviewConfig).mockResolvedValue(config);
  vi.mocked(api.getOverview).mockResolvedValue(completed);

  const onOpenPage = renderReader();

  expect(await screen.findByText("方法导读正文。")).toBeInTheDocument();
  expect(screen.getByText("这篇论文要解决脑体错配。")).toBeInTheDocument();
  expect(screen.getByText(/The authors describe what the step does/)).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "原文第 3–5 页" }));

  expect(onOpenPage).toHaveBeenCalledWith(3);
});
