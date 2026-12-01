# Paper Translation Platform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local paper translation platform that ingests PDFs, preserves
layout regions with DocLayout-YOLO and Xiaomi-OCR, translates text with Hy-MT3,
and provides a React library and PDF/Markdown reader.

**Architecture:** FastAPI owns SQLite persistence, file storage, a durable
single-worker job queue, and the model pipeline. React/Vite consumes the JSON API
and serves two routes: the paper library with custom nodes and the paper reader
with original, translated, and side-by-side modes.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, SQLite, PyMuPDF, Transformers,
DocLayout-YOLO, Xiaomi-OCR-0, Hy-MT3-7B, React 19, TypeScript, Vite, React Router,
TanStack Query, React Markdown, KaTeX, Vitest, Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-30-paper-translation-platform-design.md`

## Global Constraints

- Use Python 3.12, preferably the existing
  `C:\Users\wh109\.conda\envs\paper2trans` environment.
- Model roots are `Tencent-Hunyuan/Hy-MT3-7B`,
  `xiaomi-research/Xiaomi-OCR-0`, and
  `DocLayout-YOLO/doclayout_yolo_docstructbench_imgsz1024.pt`.
- The API exposes all 102 Hy-MT3 languages and prompts use complete Chinese
  language names.
- Inline formulas use `$...$`; display formulas use `$$...$$`; formulas are never
  translated.
- Figures and complete tables are source-image crops; captions are translated.
- Citation markers, URLs, DOIs, and code identifiers are restored verbatim after
  translation.
- One GPU translation pipeline runs at a time.
- Runtime data lives under `data/`; source and translated artifacts live under
  `data/papers/<translation-id>/`.
- Raw HTML from Markdown is never rendered.
- The application is local and single-user; no authentication is added.
- The workspace is not currently a Git repository, so tasks use test/build
  checkpoints instead of commits.

## Review Focus

- A URL that redirects to HTML, a login page, or an oversized/non-PDF response
  must fail during ingestion without creating a misleading completed record.
- Translation must preserve all protected spans, `$...$`, and `$$...$$` exactly;
  malformed model output must fail the block rather than corrupt the paper.
- Node assignment and node deletion must not break paper records; deleting a node
  moves its papers to `未归类`.
- Active jobs must survive API restarts without staying permanently stuck or
  producing duplicate completed artifacts.
- Markdown asset paths and downloaded PDFs must reject traversal and unsafe file
  access.

## File Map

```text
backend/
  app/
    api/
      health.py
      languages.py
      nodes.py
      translations.py
    catalog/
      languages.py
    core/
      config.py
      lifespan.py
    db/
      base.py
      session.py
    pipeline/
      contracts.py
      ingestion.py
      layout.py
      markdown.py
      models.py
      ocr.py
      pdf.py
      protect.py
      translator.py
    schemas/
      language.py
      node.py
      translation.py
    services/
      assets.py
      storage.py
      worker.py
    main.py
    models.py
  tests/
    conftest.py
    test_api_languages.py
    test_api_nodes.py
    test_api_translations.py
    test_ingestion.py
    test_language_catalog.py
    test_markdown.py
    test_protect.py
    test_storage.py
    test_worker.py
  pyproject.toml
frontend/
  src/
    api/client.ts
    api/types.ts
    components/
      AppShell.tsx
      LanguageSelect.tsx
      StatusBadge.tsx
    features/library/
      NewTranslationPanel.tsx
      NodeSidebar.tsx
      PaperList.tsx
    features/reader/
      MarkdownReader.tsx
      PdfReader.tsx
      ReaderToolbar.tsx
    pages/
      LibraryPage.tsx
      PaperPage.tsx
    test/setup.ts
    App.tsx
    index.css
    main.tsx
  package.json
  tsconfig.json
  vite.config.ts
  playwright.config.ts
README.md
```

---

### Task 1: Backend Foundation and Health

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/app/core/config.py`
- Create: `backend/app/main.py`
- Create: `backend/app/api/health.py`
- Test: `backend/tests/conftest.py`
- Test: `backend/tests/test_api_health.py`

**Interfaces:**
- Consumes: no application code.
- Produces: `Settings(project_root: Path, data_dir: Path, database_url: str)`;
  `create_app(settings: Settings | None = None) -> FastAPI`;
  `GET /api/health -> {"status": "ok"}`.

- [ ] **Step 1: Write the failing health test**

```python
def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: Run the test to verify it fails**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_api_health.py -v`
Expected: FAIL because the backend app or endpoint does not exist.

- [ ] **Step 3: Install backend runtime and test dependencies**

Add exact dependency ranges to `backend/pyproject.toml`, then run:

`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pip install -e backend`
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pip install pytest httpx`

- [ ] **Step 4: Create the FastAPI app, settings, test client fixture, and health route**

`Settings.from_root(root)` resolves `data/` under the repository root. The
factory stores settings on `app.state.settings`. `conftest.py` provides a
temporary settings object and `TestClient`.

- [ ] **Step 5: Run the test to verify it passes**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_api_health.py -v`
Expected: PASS.

---

### Task 2: Hy-MT3 Language Catalog

**Files:**
- Create: `backend/app/catalog/languages.py`
- Create: `backend/app/schemas/language.py`
- Create: `backend/app/api/languages.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_language_catalog.py`
- Test: `backend/tests/test_api_languages.py`

**Interfaces:**
- Consumes: FastAPI app factory from Task 1.
- Produces: `Language(code: str, en_name: str, zh_name: str)`;
  `LANGUAGES: tuple[Language, ...]`; `get_language(code: str) -> Language`;
  `GET /api/languages -> list[Language]`.

- [ ] **Step 1: Write failing catalog and API tests**

Assertions:

```python
assert len(LANGUAGES) == 102
assert len({item.code for item in LANGUAGES}) == 102
assert get_language("vi").zh_name == "越南语"
assert get_language("kk").zh_name == "阿拉伯字母哈萨克语"
assert get_language("kk-Cyrl").zh_name == "西里尔哈萨克语"
assert get_language("zh-TR").zh_name == "繁体中文"
assert client.get("/api/languages").json()[0]["code"] == "zh"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_language_catalog.py backend/tests/test_api_languages.py -v`
Expected: FAIL because the catalog does not exist.

- [ ] **Step 3: Add all 102 languages from the local Hy-MT3 README and expose the API**

Preserve official code/name pairs, including `zh-TR`, `tl`, `kk`, `kk-Cyrl`,
`mn`, and `mn-Cyrl`. Sort the API result with `zh` and `en` first, then by Chinese
name.

- [ ] **Step 4: Run the tests to verify they pass**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_language_catalog.py backend/tests/test_api_languages.py -v`
Expected: PASS with exactly 102 unique codes.

---

### Task 3: Persistence and Node API

**Files:**
- Create: `backend/app/db/base.py`
- Create: `backend/app/db/session.py`
- Create: `backend/app/models.py`
- Create: `backend/app/schemas/node.py`
- Create: `backend/app/api/nodes.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_api_nodes.py`

**Interfaces:**
- Consumes: `Settings` and app factory.
- Produces: SQLAlchemy models `Node` and `Translation`;
  `get_session(request: Request) -> Iterator[Session]`;
  `POST /api/nodes`; `GET /api/nodes`; `PATCH /api/nodes/{id}`;
  `DELETE /api/nodes/{id}`.

- [ ] **Step 1: Write failing node API tests**

Cover:

```python
created = client.post("/api/nodes", json={"name": "多模态"}).json()
assert client.get("/api/nodes").json()[0]["name"] == "多模态"
assert client.post("/api/nodes", json={"name": "多模态"}).status_code == 409
assert client.patch(f"/api/nodes/{created['id']}", json={"name": "多模态论文"}).status_code == 200
```

Also create a translation with `node_id`, delete the node, and assert the
translation's `node_id` becomes null.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_api_nodes.py -v`
Expected: FAIL because persistence and routes do not exist.

- [ ] **Step 3: Implement SQLite models, sessions, startup table creation, and node routes**

Use UUID strings, UTC timestamps, a unique node name, and an ON-DELETE SET NULL
relationship from translations to nodes. Return conflict errors for duplicate
names and not-found errors for missing IDs.

- [ ] **Step 4: Run the tests to verify they pass**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_api_nodes.py -v`
Expected: PASS.

---

### Task 4: Translation Persistence API

**Files:**
- Create: `backend/app/schemas/translation.py`
- Create: `backend/app/api/translations.py`
- Create: `backend/app/services/storage.py`
- Modify: `backend/app/models.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_api_translations.py`
- Test: `backend/tests/test_storage.py`

**Interfaces:**
- Consumes: language catalog, translation model, SQLite sessions.
- Produces: `create_translation_dir(data_dir: Path, translation_id: str) -> Path`;
  `safe_child(root: Path, relative: str) -> Path`;
  `POST /api/translations -> TranslationRead`;
  `GET /api/translations`; `GET /api/translations/{id}`;
  `PATCH /api/translations/{id}`; `POST /api/translations/{id}/retry`.

- [ ] **Step 1: Write failing storage and API tests**

Assertions:

```python
assert safe_child(root, "assets/a.png").is_relative_to(root)
with pytest.raises(ValueError):
    safe_child(root, "../outside.pdf")

response = client.post("/api/translations", json={
    "source_kind": "url",
    "source_value": "https://example.com/paper.pdf",
    "target_language_code": "vi",
})
assert response.status_code == 202
assert response.json()["status"] == "queued"
assert response.json()["target_language_name_zh"] == "越南语"
```

Patch assignment to a valid node, reject an unknown node, retry a failed record,
and reject unknown language codes.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_storage.py backend/tests/test_api_translations.py -v`
Expected: FAIL because storage and routes do not exist.

- [ ] **Step 3: Implement translation records, validation, list/detail/update/retry routes, and safe storage paths**

Queueing is represented by setting `status="queued"`. File enqueue integration
is added in Task 9. Responses include all fields needed by the library and
reader. Unknown node IDs return `422`; not-found records return `404`.

`POST /api/translations` accepts JSON for `url` and `local_path`, and
`multipart/form-data` for `upload`. Both forms require `target_language_code`.
The API records the original filename or URL and returns `202`.

- [ ] **Step 4: Run the tests to verify they pass**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_storage.py backend/tests/test_api_translations.py -v`
Expected: PASS.

---

### Task 5: Input Ingestion

**Files:**
- Create: `backend/app/pipeline/ingestion.py`
- Modify: `backend/app/api/translations.py`
- Test: `backend/tests/test_ingestion.py`

**Interfaces:**
- Consumes: `Translation`, managed paper directory, HTTP client.
- Produces:
  `IngestionService.ingest(source_kind: str, source_value: str | Path, destination: Path) -> IngestedPaper`;
  `IngestedPaper(title: str, pdf_path: Path, canonical_source: str)`.

- [ ] **Step 1: Write failing ingestion tests with mocked HTTP responses**

Cover:

```python
assert direct_pdf_source["Content-Type"] == "application/pdf"
assert resolve_arxiv_pdf("https://arxiv.org/abs/2611.27673").endswith("/pdf/2611.27673")
with pytest.raises(IngestionError):
    ingest_html_response()
with pytest.raises(IngestionError):
    ingest_oversized_response()
```

Also assert upload bytes with `%PDF-` are copied and that a missing local path or
non-PDF local file is rejected.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_ingestion.py -v`
Expected: FAIL because ingestion does not exist.

- [ ] **Step 3: Implement upload, local-path, and URL ingestion**

Accept only HTTP(S), cap downloads at 100 MB, follow a small redirect limit, use
`citation_pdf_url` or arXiv URL rewriting for HTML landing pages, validate the
`%PDF-` signature, and copy every accepted source into managed storage.

- [ ] **Step 4: Run the tests to verify they pass**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_ingestion.py -v`
Expected: PASS.

---

### Task 6: Protected Translation and Markdown Assembly

**Files:**
- Create: `backend/app/pipeline/contracts.py`
- Create: `backend/app/pipeline/protect.py`
- Create: `backend/app/pipeline/markdown.py`
- Test: `backend/tests/test_protect.py`
- Test: `backend/tests/test_markdown.py`

**Interfaces:**
- Consumes: `Language`.
- Produces:
  `protect_spans(text: str) -> ProtectedText` where `ProtectedText` has
  `text: str`, `spans: list[ProtectedSpan]`, and `placeholder_count: int`;
  `restore_spans(text: str, protected: ProtectedText) -> str`;
  `Block(kind: BlockKind, source_text: str | None, translated_text: str | None, asset_path: str | None)`;
  `assemble_markdown(title: str, blocks: list[Block], asset_prefix: str) -> str`.

- [ ] **Step 1: Write failing protection and Markdown tests**

Cover exact restoration:

```python
text = r"Our method $x_i=\alpha y_i$ improves [12], see https://example.com/a."
protected = protect_spans(text)
restored = restore_spans(protected.text, protected)
assert restored == text
assert protected.placeholder_count == 3

markdown = assemble_markdown("标题", [
    Block(kind="paragraph", source_text="Result", translated_text="结果", asset_path=None),
    Block(kind="formula", source_text=r"$$E=mc^2$$", translated_text=None, asset_path=None),
    Block(kind="table", source_text=None, translated_text=None, asset_path="assets/t1.png"),
], "")
assert "$...$" not in markdown
assert r"$$E=mc^2$$" in markdown
assert "![Table](assets/t1.png)" in markdown
```

Add tests for code identifiers, DOIs, missing placeholders, headings, figure
captions, and rejecting asset paths containing `..`.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_protect.py backend/tests/test_markdown.py -v`
Expected: FAIL because protection and assembly do not exist.

- [ ] **Step 3: Implement placeholder protection and deterministic Markdown assembly**

Use collision-resistant tokens containing a per-call nonce. Protect inline and
display formulas, bracketed citations, URLs, DOIs, and backticked code
identifiers. Translation assembly restores placeholders before writing Markdown.
Image-only blocks use readable captions such as `Figure` or `Table`.

- [ ] **Step 4: Run the tests to verify they pass**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_protect.py backend/tests/test_markdown.py -v`
Expected: PASS.

---

### Task 7: PDF, Layout, and OCR Adapters

**Files:**
- Create: `backend/app/pipeline/pdf.py`
- Create: `backend/app/pipeline/layout.py`
- Create: `backend/app/pipeline/ocr.py`
- Create: `backend/app/pipeline/models.py`
- Test: `backend/tests/test_pipeline_adapters.py`

**Interfaces:**
- Consumes: local model paths and PDF page images.
- Produces:
  `PdfRenderer.render(pdf_path: Path, output_dir: Path) -> list[RenderedPage]`;
  `LayoutDetector.detect(page: RenderedPage) -> list[LayoutRegion]`;
  `OcrEngine.recognize(page_image: Path, region: LayoutRegion) -> str`;
  `RenderedPage(page_number: int, image_path: Path, width: int, height: int)`;
  `LayoutRegion(kind: BlockKind, bbox: tuple[float, float, float, float], confidence: float)`.

- [ ] **Step 1: Write failing adapter contract tests with a one-page fixture PDF**

Assertions:

```python
pages = renderer.render(fixture_pdf, tmp_path)
assert len(pages) == 1
assert pages[0].image_path.exists()
assert pages[0].width > 0

regions = fake_layout.detect(pages[0])
assert regions[0].kind in {"title", "text", "caption", "figure", "table", "formula", "reference"}
assert fake_ocr.recognize(pages[0].image_path, regions[0]) == "Fixture text"
```

Also test model-path validation returns a clear error when a model is absent.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_adapters.py -v`
Expected: FAIL because adapters do not exist.

- [ ] **Step 3: Install PyMuPDF and implement lazy model adapters**

Render pages at 180 DPI. Use DocLayout-YOLO labels and crop coordinates. Keep
real model imports inside constructor or load methods so unit tests can import
modules without loading 14 GB of weights.

- [ ] **Step 4: Run the tests to verify they pass**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_adapters.py -v`
Expected: PASS.

---

### Task 8: Hy-MT3 Translator Adapter

**Files:**
- Create: `backend/app/pipeline/translator.py`
- Test: `backend/tests/test_translator.py`

**Interfaces:**
- Consumes: `Language`, `ProtectedText`.
- Produces:
  `HyMtTranslator.translate(text: str, target: Language) -> str`;
  `FakeTranslator.translate(text: str, target: Language) -> str`;
  `TranslationEngine.translate_block(source_text: str, target: Language) -> str`.

- [ ] **Step 1: Write failing translator tests with a fake tokenizer/model**

Assertions:

```python
prompt = build_translation_prompt("Hello", get_language("vi"))
assert "越南语" in prompt
assert "只需要输出翻译后的结果" in prompt
assert engine.translate_block("Hello [1]", get_language("vi")) == "Xin chào [1]"
```

Test that unloaded models load once, oversized text splits, missing placeholders
raise `TranslationError`, and model exceptions raise a stage-specific error.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_translator.py -v`
Expected: FAIL because the translator does not exist.

- [ ] **Step 3: Implement the lazy Transformers adapter and block translation wrapper**

Use `AutoTokenizer` and `AutoModelForCausalLM` with `dtype=torch.bfloat16` and
`device_map="auto"`. Apply the chat template, use the official Chinese prompt,
and restore protected spans with strict validation.

- [ ] **Step 4: Run the tests to verify they pass**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_translator.py -v`
Expected: PASS.

---

### Task 9: Durable Worker and Pipeline Orchestration

**Files:**
- Create: `backend/app/services/worker.py`
- Create: `backend/app/core/lifespan.py`
- Modify: `backend/app/pipeline/models.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_worker.py`

**Interfaces:**
- Consumes: ingestion, renderer, layout detector, OCR engine, translator, Markdown
  assembly, and SQLite sessions.
- Produces:
  `TranslationWorker(session_factory, pipeline, stop_event).run_forever() -> None`;
  `Pipeline.run(translation_id: str) -> None`;
  lifecycle startup recovery for active statuses.

- [ ] **Step 1: Write failing worker tests with a fake pipeline**

Assertions:

```python
worker.process_once()
assert repository.get(translation_id).status == "completed"
worker.process_once()
assert pipeline.call_count == 2

repository.mark("translating")
recover_active_jobs(repository)
assert repository.get(id).status == "queued"
```

Test stage progress order, one retry after a pipeline failure, failure state,
retry endpoint requeue, and startup recovery.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_worker.py -v`
Expected: FAIL because the worker does not exist.

- [ ] **Step 3: Implement the durable single-worker queue and pipeline stages**

The worker claims the oldest queued row atomically, updates each stage and
progress value, and writes artifacts into the managed paper directory. The
FastAPI lifespan starts and stops the worker. Active rows are reset to `queued`
on startup.

- [ ] **Step 4: Run the tests to verify they pass**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_worker.py -v`
Expected: PASS.

---

### Task 10: Artifact Delivery, Export, and Backend Integration

**Files:**
- Modify: `backend/app/api/translations.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_api_artifacts.py`

**Interfaces:**
- Consumes: completed translation artifacts.
- Produces:
  `GET /api/translations/{id}/source.pdf`;
  `GET /api/translations/{id}/translated.md`;
  `GET /api/translations/{id}/assets/{asset_name}`;
  `GET /api/translations/{id}/export` returning a zip archive.

- [ ] **Step 1: Write failing artifact tests**

Assertions:

```python
assert client.get(f"/api/translations/{id}/source.pdf").headers["content-type"] == "application/pdf"
assert client.get(f"/api/translations/{id}/translated.md").text.startswith("#")
assert client.get(f"/api/translations/{id}/assets/missing.png").status_code == 404
assert client.get(f"/api/translations/{id}/export").headers["content-type"] == "application/zip"
```

Attempt `../source.pdf` in the asset route and assert rejection. Request artifacts
for a non-completed paper and assert `409`.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_api_artifacts.py -v`
Expected: FAIL because artifact routes do not exist.

- [ ] **Step 3: Implement safe file responses and zip export**

Use `FileResponse` for PDF/Markdown/assets. Build export archives in memory or a
temporary managed directory containing `translated.md` and `assets/`.

- [ ] **Step 4: Run the full backend suite**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests -v`
Expected: PASS.

---

### Task 11: Frontend Scaffold and API Client

**Files:**
- Create: `frontend/package.json`
- Create: `frontend/tsconfig.json`
- Create: `frontend/vite.config.ts`
- Create: `frontend/src/main.tsx`
- Create: `frontend/src/App.tsx`
- Create: `frontend/src/api/client.ts`
- Create: `frontend/src/api/types.ts`
- Create: `frontend/src/components/AppShell.tsx`
- Create: `frontend/src/components/StatusBadge.tsx`
- Create: `frontend/src/index.css`
- Create: `frontend/src/test/setup.ts`
- Test: `frontend/src/components/StatusBadge.test.tsx`

**Interfaces:**
- Consumes: backend JSON API.
- Produces: typed API functions
  `listTranslations`, `getTranslation`, `createTranslation`, `updateTranslation`, `retryTranslation`,
  `listNodes`, `createNode`, `renameNode`, `deleteNode`, and `listLanguages`;
  routes `/` and `/papers/:id`.

- [ ] **Step 1: Create the Vite scaffold and write a failing status badge test**

Expected behavior:

```tsx
render(<StatusBadge status="translating" />)
expect(screen.getByText("翻译中")).toBeVisible()
```

- [ ] **Step 2: Install dependencies and run the test to verify it fails**

Run:
`npm install`
`npm test -- --run src/components/StatusBadge.test.tsx`
Expected: FAIL before `StatusBadge` exists.

- [ ] **Step 3: Implement the app shell, route skeleton, API types, client, and status badge**

Use lucide-react for icons and TanStack Query for server state. Define shared
types matching backend JSON exactly. The initial pages may render loading and
empty states until later tasks.

- [ ] **Step 4: Run type checking and the test**

Run:
`npm run typecheck`
`npm test -- --run src/components/StatusBadge.test.tsx`
Expected: PASS.

---

### Task 12: Library, New Translation, Nodes, and Drag/Drop

**Files:**
- Create: `frontend/src/components/LanguageSelect.tsx`
- Create: `frontend/src/features/library/NewTranslationPanel.tsx`
- Create: `frontend/src/features/library/NodeSidebar.tsx`
- Create: `frontend/src/features/library/PaperList.tsx`
- Create: `frontend/src/pages/LibraryPage.tsx`
- Modify: `frontend/src/App.tsx`
- Test: `frontend/src/features/library/LibraryPage.test.tsx`

**Interfaces:**
- Consumes: API client and language catalog.
- Produces: complete library workflow with node filters, source input modes,
  language search, create action, status polling, and native drag/drop.

- [ ] **Step 1: Write failing library tests**

Cover:

```tsx
expect(screen.getByText("未归类")).toBeVisible()
await user.type(screen.getByLabelText("语言"), "越南")
expect(screen.getByRole("option", { name: /越南语/ })).toBeVisible()
await user.click(screen.getByRole("button", { name: "开始翻译" }))
expect(createTranslation).toHaveBeenCalledWith(expect.objectContaining({ target_language_code: "vi" }))
```

Add a drag/drop test that drops a paper onto `多模态` and expects
`updateTranslation(id, {node_id: nodeId})`.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`npm test -- --run src/features/library/LibraryPage.test.tsx`
Expected: FAIL because the library workflow does not exist.

- [ ] **Step 3: Implement the library UI**

Use a compact header form with URL/upload/local-path modes, a searchable language
combobox, a left node sidebar with add/rename/delete controls, and dense paper
rows. Poll active translations every 1.5 seconds. Drop targets update node
assignment and refresh both list and counts.

- [ ] **Step 4: Run the tests and build**

Run:
`npm test -- --run src/features/library/LibraryPage.test.tsx`
`npm run build`
Expected: PASS and successful production build.

---

### Task 13: Paper Reader and Markdown Rendering

**Files:**
- Create: `frontend/src/features/reader/PdfReader.tsx`
- Create: `frontend/src/features/reader/MarkdownReader.tsx`
- Create: `frontend/src/features/reader/ReaderToolbar.tsx`
- Create: `frontend/src/pages/PaperPage.tsx`
- Modify: `frontend/src/App.tsx`
- Test: `frontend/src/pages/PaperPage.test.tsx`

**Interfaces:**
- Consumes: `GET /api/translations/{id}` and artifact URLs.
- Produces: responsive original/translated/side-by-side reader with safe KaTeX
  rendering, retry, and export actions.

- [ ] **Step 1: Write failing reader tests**

Cover:

```tsx
expect(screen.getByTitle("原文 PDF")).toHaveAttribute("src", "/api/translations/id/source.pdf")
await user.click(screen.getByRole("button", { name: "译文" }))
expect(screen.getByTestId("translated-reader")).toBeVisible()
expect(screen.queryByTitle("原文 PDF")).not.toBeInTheDocument()

render(<MarkdownReader markdown={String.raw`公式 $x^2$ 和 $$E=mc^2$$`} />)
expect(document.querySelector(".katex")).not.toBeNull()
```

Also test `并排` mode, completed-only export, failure retry, and mobile
one-pane behavior.

- [ ] **Step 2: Run the tests to verify they fail**

Run:
`npm test -- --run src/pages/PaperPage.test.tsx`
Expected: FAIL because the reader does not exist.

- [ ] **Step 3: Implement the reader**

Embed the source PDF in an iframe. Fetch Markdown and render it with
`react-markdown`, `remark-gfm`, `remark-math`, and `rehype-katex`; rewrite
relative asset URLs to the API asset route; disable raw HTML. Use CSS grid for
the desktop split view and one-pane tabs at widths below 900 px.

- [ ] **Step 4: Run tests, typecheck, and build**

Run:
`npm test -- --run src/pages/PaperPage.test.tsx`
`npm run typecheck`
`npm run build`
Expected: PASS.

---

### Task 14: End-to-End Setup, Real Model Smoke Test, and Documentation

**Files:**
- Create: `README.md`
- Create: `frontend/playwright.config.ts`
- Create: `frontend/tests/app.spec.ts`
- Create: `scripts/dev.ps1`
- Modify: `backend/pyproject.toml`
- Modify: `frontend/package.json`

**Interfaces:**
- Consumes: complete backend and frontend.
- Produces: documented local startup, automated app smoke test, and a verified
  real-model pipeline run.

- [ ] **Step 1: Write the failing browser smoke test**

Cover:

```ts
await page.goto("/");
await expect(page.getByRole("heading", { name: "论文翻译" })).toBeVisible();
await page.getByRole("button", { name: "新建翻译" }).click();
await expect(page.getByLabel("语言")).toBeVisible();
await page.screenshot({ path: "test-results/library-desktop.png", fullPage: true });
```

Run it at desktop and mobile widths.

- [ ] **Step 2: Run the browser test to verify it fails**

Run:
`npm run test:e2e`
Expected: FAIL until the app is running through the documented dev script.

- [ ] **Step 3: Add startup scripts and documentation**

Document the Python environment, dependency installation, model paths, runtime
data directory, backend startup, frontend startup, and production build. The dev
script starts FastAPI on `127.0.0.1:8000` and Vite on `127.0.0.1:5173`.

- [ ] **Step 4: Run a short real-model translation smoke test**

Use a small generated one-page PDF with a heading, one paragraph containing
`$x^2$`, one display formula, one table image, and a caption. Run the real
pipeline to Chinese or Vietnamese. Verify:

- `source.pdf` exists.
- `translated.md` exists.
- Formula markers survive exactly.
- Table asset exists and is not translated.
- The API reaches `completed`.

Expected: the job completes and the Markdown artifact contains the preserved
formula spans and a table image.

- [ ] **Step 5: Run all automated checks**

Run:
`& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests -v`
`npm run typecheck`
`npm test -- --run`
`npm run build`
`npm run test:e2e`
Expected: all pass.

- [ ] **Step 6: Perform visual verification**

Use Playwright screenshots at 1440x900 and 390x844. Confirm:

- No text overlaps or horizontal overflow.
- Library rows, language selector, node sidebar, and drag targets are usable.
- Reader modes switch correctly.
- PDF and Markdown panes do not overlap.
- Completed, queued, and failed statuses remain legible.
