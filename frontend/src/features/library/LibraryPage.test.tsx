import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import * as api from "../../api/client";
import { LibraryPage } from "../../pages/LibraryPage";

vi.mock("../../api/client", () => ({
  createTranslation: vi.fn(),
  deleteTranslation: vi.fn(),
  deleteNode: vi.fn(),
  createNode: vi.fn(),
  getOverviewConfig: vi.fn(),
  listLanguages: vi.fn(),
  listNodes: vi.fn(),
  listTranslations: vi.fn(),
  renameNode: vi.fn(),
  updateTranslation: vi.fn(),
}));

const paper = {
  id: "paper-1",
  title: "A Useful Paper",
  source_kind: "url" as const,
  source_value: "https://example.com/paper.pdf",
  source_pdf_path: null,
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

function renderLibrary() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <LibraryPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getOverviewConfig).mockResolvedValue({
    enabled: false,
    backend: "off",
    provider_label: "",
    model: "",
    missing: [],
    api_base: "",
    api_key_set: false,
    api_key_hint: "",
    reasoning_effort: "low",
    source: "env",
  });
  vi.mocked(api.listLanguages).mockResolvedValue([
    { code: "vi", en_name: "Vietnamese", zh_name: "越南语" },
    { code: "ja", en_name: "Japanese", zh_name: "日语" },
  ]);
  vi.mocked(api.listNodes).mockResolvedValue([
    { id: "node-1", name: "多模态", created_at: "2026-11-30T00:00:00Z" },
  ]);
  vi.mocked(api.listTranslations).mockResolvedValue([paper]);
  vi.mocked(api.createTranslation).mockResolvedValue({ ...paper, status: "queued" });
  vi.mocked(api.deleteTranslation).mockResolvedValue();
  vi.mocked(api.updateTranslation).mockResolvedValue({ ...paper, node_id: "node-1" });
});

test("searches languages and creates a URL translation", async () => {
  const user = userEvent.setup();
  renderLibrary();

  expect(await screen.findByText("未归类")).toBeVisible();
  await user.click(screen.getByLabelText("语言"));
  await user.type(screen.getByLabelText("语言"), "越南");
  await user.click(await screen.findByRole("option", { name: /越南语/ }));
  await user.type(screen.getByLabelText("论文链接"), "https://example.com/paper.pdf");
  await user.click(screen.getByRole("button", { name: "开始翻译" }));

  await waitFor(() => {
    expect(api.createTranslation).toHaveBeenCalled();
    expect(vi.mocked(api.createTranslation).mock.calls[0][0]).toEqual(
      expect.objectContaining({
        source_kind: "url",
        source_value: "https://example.com/paper.pdf",
        target_language_code: "vi",
      }),
    );
  });
});

test("keeps the overview pill disabled until a model API is configured", async () => {
  renderLibrary();

  const pill = await screen.findByRole("switch", { name: /同时生成总结/ });
  await waitFor(() => expect(pill).toBeDisabled());
  expect(pill).toHaveAttribute("aria-checked", "false");
});

test("sends the overview flag when the pill is switched on", async () => {
  vi.mocked(api.getOverviewConfig).mockResolvedValue({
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
  });
  const user = userEvent.setup();
  renderLibrary();

  const pill = await screen.findByRole("switch", { name: /同时生成总结/ });
  await waitFor(() => expect(pill).toBeEnabled());
  await user.click(pill);
  expect(pill).toHaveAttribute("aria-checked", "true");
  await user.type(screen.getByLabelText("论文链接"), "https://example.org/paper.pdf");
  await user.click(screen.getByLabelText("语言"));
  await user.type(screen.getByLabelText("语言"), "越南");
  await user.click(await screen.findByRole("option", { name: /越南语/ }));
  await user.click(screen.getByRole("button", { name: "开始翻译" }));

  await waitFor(() => {
    expect(vi.mocked(api.createTranslation).mock.calls[0][0]).toEqual(
      expect.objectContaining({ generate_overview: true }),
    );
  });
});

test("drops a paper onto a custom node", async () => {  renderLibrary();

  const paperTitle = await screen.findByText("A Useful Paper");
  const row = paperTitle.closest("[draggable='true']");
  const node = screen.getByTestId("node-node-1");
  const dataTransfer = {
    getData: vi.fn(() => "paper-1"),
    setData: vi.fn(),
  };

  fireEvent.dragStart(row!, { dataTransfer });
  fireEvent.drop(node, { dataTransfer });

  await waitFor(() => {
    expect(api.updateTranslation).toHaveBeenCalledWith("paper-1", { node_id: "node-1" });
  });
});

test("deletes a completed paper after confirmation", async () => {
  const user = userEvent.setup();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderLibrary();

  const deleteButton = await screen.findByRole("button", {
    name: "删除论文 A Useful Paper",
  });
  await user.click(deleteButton);

  await waitFor(() => {
    expect(api.deleteTranslation).toHaveBeenCalledWith("paper-1");
  });
});

test("does not show delete action for an active paper", async () => {
  vi.mocked(api.listTranslations).mockResolvedValue([
    { ...paper, status: "translating", progress: 45 },
  ]);
  renderLibrary();

  expect(await screen.findByText("A Useful Paper")).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "删除论文 A Useful Paper" }),
  ).not.toBeInTheDocument();
});

test("cancels a queued paper instead of deleting it", async () => {
  const user = userEvent.setup();
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  vi.mocked(api.listTranslations).mockResolvedValue([
    { ...paper, status: "queued", progress: 0, queue_position: 2 },
  ]);
  renderLibrary();

  await user.click(
    await screen.findByRole("button", { name: "取消排队 A Useful Paper" }),
  );

  await waitFor(() => {
    expect(confirm).toHaveBeenCalledWith(
      "确定取消《A Useful Paper》的排队？已上传的 PDF 会一并删除。",
    );
    expect(api.deleteTranslation).toHaveBeenCalledWith("paper-1");
  });
});
