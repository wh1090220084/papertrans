import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";

import * as api from "../api/client";
import { SettingsPage } from "./SettingsPage";

vi.mock("../api/client", () => ({
  getOverviewConfig: vi.fn(),
  updateOverviewConfig: vi.fn(),
  testOverviewConfig: vi.fn(),
  listProviderModels: vi.fn(),
  getCsdnConfig: vi.fn(),
  saveCsdnConfig: vi.fn(),
  checkCsdnCookie: vi.fn(),
}));

const mocked = vi.mocked(api);

const emptyCsdn = {
  configured: false,
  username: "",
  tags: [],
  categories: "",
  cookie_hint: "",
};

function renderSettings(path: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocked.getCsdnConfig.mockResolvedValue(emptyCsdn);
});

test("settings holds both sections behind tabs", async () => {
  mocked.getOverviewConfig.mockResolvedValue({
    backend: "api",
    api_base: "",
    api_key_set: false,
    api_key_hint: "",
    model: "",
    reasoning_effort: "low",
    max_chars: 120000,
    enabled: false,
    source: "ui",
    provider_label: "",
  } as never);

  renderSettings("/settings");

  expect(await screen.findByRole("heading", { name: "设置" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /模型接口/ })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("tab", { name: /CSDN 发布/ })).toBeInTheDocument();
  expect(await screen.findByText("接口地址")).toBeInTheDocument();
});

test("the csdn tab exposes the two credential fields", async () => {
  renderSettings("/settings?tab=csdn");

  expect(await screen.findByLabelText("UserToken")).toBeInTheDocument();
  expect(screen.getByLabelText("UserName")).toBeInTheDocument();
});

test("saving composes the cookie header from the two fields", async () => {
  mocked.saveCsdnConfig.mockResolvedValue({
    configured: true,
    username: "tester",
    tags: ["论文翻译"],
    categories: "",
    cookie_hint: "已保存（31 字符）",
  });
  mocked.checkCsdnCookie.mockResolvedValue({ ok: true, username: "tester", recent_titles: [] });

  renderSettings("/settings?tab=csdn");

  await userEvent.type(await screen.findByLabelText("UserToken"), "abc123");
  await userEvent.type(screen.getByLabelText("UserName"), "tester");
  await userEvent.click(screen.getByRole("button", { name: "保存并验证" }));

  await waitFor(() =>
    expect(mocked.saveCsdnConfig).toHaveBeenCalledWith({
      cookie: "UserToken=abc123; UserName=tester",
      username: "tester",
    }),
  );
});
