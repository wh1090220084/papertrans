import { expect, test } from "@playwright/test";

test("library opens with paper source and language controls", async ({ page }, testInfo) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "论文翻译" })).toBeVisible();
  await expect(page.getByLabel("论文链接")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "语言", exact: true })).toBeVisible();
  await expect(page.getByTestId("node-uncategorized")).toBeVisible();

  await page.screenshot({
    path: `test-results/library-${testInfo.project.name}.png`,
    fullPage: true,
  });
});

test("reader switches modes and renders translated Markdown", async ({ page }, testInfo) => {
  const paper = {
    id: "paper-demo",
    title: "Multimodal Retrieval for Scientific Documents",
    source_kind: "url",
    source_value: "https://example.com/paper.pdf",
    source_pdf_path: "source.pdf",
    target_language_code: "zh",
    target_language_name_zh: "中文",
    target_language_name_en: "Chinese",
    node_id: null,
    status: "completed",
    progress: 100,
    error_message: null,
    created_at: "2026-11-30T00:00:00Z",
    updated_at: "2026-11-30T00:00:00Z",
    completed_at: "2026-11-30T00:00:00Z",
  };
  await page.route("**/api/translations/paper-demo", (route) =>
    route.fulfill({ json: paper }),
  );
  await page.route("**/api/translations/paper-demo/translated.md", (route) =>
    route.fulfill({
      contentType: "text/markdown; charset=utf-8",
      body: "# 多模态科学文档检索\n\n译文正文与公式 $x^2+y^2=z^2$。\n\n$$E=mc^2$$",
    }),
  );
  await page.route("**/api/translations/paper-demo/source.pdf", (route) =>
    route.fulfill({ contentType: "application/pdf", body: "%PDF-1.7\n%%EOF" }),
  );

  await page.goto("/papers/paper-demo");
  await expect(page.getByTitle("原文 PDF")).toBeVisible();
  await page.getByRole("button", { name: "译文" }).click();
  await expect(page.getByTestId("translated-reader")).toContainText("多模态科学文档检索");
  await expect(page.getByTitle("原文 PDF")).toHaveCount(0);
  await page.getByRole("button", { name: "并排" }).click();
  await expect(page.getByTitle("原文 PDF")).toBeVisible();

  await page.screenshot({
    path: `test-results/reader-${testInfo.project.name}.png`,
    fullPage: true,
  });
});
