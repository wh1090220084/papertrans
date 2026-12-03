import { render, screen } from "@testing-library/react";

import { StatusBadge } from "./StatusBadge";

test("renders translating status in Chinese", () => {
  render(<StatusBadge status="translating" />);
  expect(screen.getByText("翻译中")).toBeVisible();
});

test("shows the place in line for a queued paper", () => {
  render(<StatusBadge status="queued" queuePosition={2} />);
  expect(screen.getByText("排队中 · 第 2 位")).toBeVisible();
});

test("does not show a place in line once the job starts", () => {
  render(<StatusBadge status="ocr" queuePosition={1} />);
  expect(screen.getByText("识别文字")).toBeVisible();
});
