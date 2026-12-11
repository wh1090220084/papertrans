import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import * as api from "../../api/client";
import { PublishDialog } from "./PublishDialog";

vi.mock("../../api/client", () => ({
  getCsdnConfig: vi.fn(),
  listPublishes: vi.fn(),
  publishToCsdn: vi.fn(),
}));

const mocked = vi.mocked(api);

function renderDialog() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <PublishDialog paperId="paper-id" onClose={() => {}} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocked.listPublishes.mockResolvedValue([]);
});

test("points at the settings page when nothing is configured", async () => {
  mocked.getCsdnConfig.mockResolvedValue({
    configured: false,
    username: "",
    tags: [],
    categories: "",
    cookie_hint: "",
  });
  renderDialog();

  expect(await screen.findByText("还没配置 CSDN 登录态")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "去设置里填写" })).toHaveAttribute(
    "href",
    "/settings?tab=csdn",
  );
  expect(screen.queryByText("发布什么")).not.toBeInTheDocument();
});

test("offers draft first once configured", async () => {
  mocked.getCsdnConfig.mockResolvedValue({
    configured: true,
    username: "tester",
    tags: ["论文翻译"],
    categories: "",
    cookie_hint: "已保存（80 字符）",
  });
  renderDialog();

  await waitFor(() => expect(screen.getByText("发布什么")).toBeInTheDocument());
  expect(screen.getByRole("button", { name: "存为草稿" })).toBeInTheDocument();
  expect(screen.getByDisplayValue("论文翻译")).toBeInTheDocument();
});
