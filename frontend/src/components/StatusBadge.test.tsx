import { render, screen } from "@testing-library/react";

import { StatusBadge } from "./StatusBadge";

test("renders translating status in Chinese", () => {
  render(<StatusBadge status="translating" />);
  expect(screen.getByText("翻译中")).toBeVisible();
});
