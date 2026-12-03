import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";

import * as api from "../api/client";
import { MarkdownReader } from "../features/reader/MarkdownReader";
import { PaperPage } from "./PaperPage";

vi.mock("../api/client", () => ({
  getTranslation: vi.fn(),
  getTranslatedMarkdown: vi.fn(),
  retryTranslation: vi.fn(),
  translationExportUrl: (id: string) => `/api/translations/${id}/export`,
}));

const completedPaper = {
  id: "paper-id",
  title: "Translated Paper",
  source_kind: "url" as const,
  source_value: "https://example.com/paper.pdf",
  source_pdf_path: "source.pdf",
  target_language_code: "vi",
  target_language_name_zh: "越南语",
  target_language_name_en: "Vietnamese",
  node_id: null,
  status: "completed" as const,
  progress: 100,
  error_message: null,
  queue_position: null,
  created_at: "2026-11-30T00:00:00Z",
  updated_at: "2026-11-30T00:00:00Z",
  completed_at: "2026-11-30T00:00:00Z",
};

function renderPaper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter
        initialEntries={["/papers/paper-id"]}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <Routes>
          <Route path="/papers/:id" element={<PaperPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.mocked(api.getTranslation).mockResolvedValue(completedPaper);
  vi.mocked(api.getTranslatedMarkdown).mockResolvedValue("# 标题\n\n译文内容");
});

test("switches from split view to translated Markdown only", async () => {
  const user = userEvent.setup();
  renderPaper();

  expect(await screen.findByTitle("原文 PDF")).toHaveAttribute(
    "src",
    "/api/translations/paper-id/source.pdf",
  );
  expect(screen.getByRole("link", { name: "导出 Markdown" })).toHaveAttribute(
    "href",
    "/api/translations/paper-id/export",
  );
  await user.click(screen.getByRole("button", { name: "译文" }));

  expect(await screen.findByTestId("translated-reader")).toBeVisible();
  expect(screen.queryByTitle("原文 PDF")).not.toBeInTheDocument();
  expect(screen.getByText("译文内容")).toBeVisible();
});

test("renders inline and display formulas with KaTeX", async () => {
  render(
    <MarkdownReader
      markdown={String.raw`公式 $x^2$

$$
\begin{array} { r } { E = mc^2 } \end{array} \tag{1}
$$`}
      paperId="paper-id"
    />,
  );

  await waitFor(() => {
    expect(document.querySelector(".katex-display")).not.toBeNull();
  });
});

test("offers retry for failed translations and export only when complete", async () => {
  vi.mocked(api.getTranslation).mockResolvedValue({
    ...completedPaper,
    status: "failed",
    progress: 52,
    error_message: "OCR failed",
    completed_at: null,
  });
  const user = userEvent.setup();
  renderPaper();

  expect(await screen.findByText("OCR failed")).toBeVisible();
  expect(screen.queryByRole("link", { name: "导出 Markdown" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "重试翻译" }));

  await waitFor(() => {
    expect(api.retryTranslation).toHaveBeenCalledWith("paper-id");
  });
});
