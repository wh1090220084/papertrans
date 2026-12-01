# Staged Pipeline Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Persist each PDF processing stage, resume without repeating valid work, and batch Xiaomi OCR conservatively so failed and repeated jobs no longer rerun the full pipeline.

**Architecture:** Add atomic JSON cache primitives, make the PDF renderer manifest-aware, and add layout/OCR cache orchestration to the existing runner. OCR remains region-based, processes one page at a time, commits blocks per page, and falls back from batched Xiaomi inference to single-region inference when a batch fails.

**Tech Stack:** Python 3.12, PyMuPDF, Pillow, SQLAlchemy, pytest, Hugging Face Transformers, Xiaomi-OCR-0, PaddleX layout detection.

**Spec:** `docs/superpowers/specs/2026-12-01-staged-pipeline-cache-design.md`

## Global Constraints

- Process one paper at a time on the local RTX 3090.
- Keep region-based OCR; do not replace it with whole-page parsing.
- Never treat a partially written cache file as valid.
- Invalidate rendering by source PDF hash, renderer version, and DPI.
- Invalidate layout by source PDF hash and layout analyzer version.
- Invalidate OCR by layout cache key and OCR engine version.
- Preserve source text and translated text when page, reading order, and source text still match.
- Keep progress monotonic within one pipeline attempt.
- Keep figures and tables as source-image crops and do not OCR their pixels.
- Do not change the public API in this plan.

## Review Focus

- A changed `source.pdf` under the same translation ID must not reuse old rendered pages, layout, or OCR.
- A corrupt, truncated, or mismatched cache file must be ignored and regenerated.
- Batched OCR results must remain in input-region order so text cannot move between blocks.
- A failure on page N must retain completed page records and OCR artifacts from pages 1 through N-1.
- A GPU memory error during a multi-region OCR batch must fall back to single-region inference instead of failing the paper.

---

### Task 1: Atomic Stage Artifact Primitives

**Files:**
- Create: `backend/app/pipeline/artifacts.py`
- Create: `backend/tests/test_pipeline_artifacts.py`

**Interfaces:**
- Consumes: `LayoutRegion` from `app.pipeline.models`.
- Produces:
  - `file_sha256(path: Path) -> str`
  - `build_cache_key(*parts: str) -> str`
  - `write_json_atomic(path: Path, payload: dict) -> None`
  - `read_json_cache(path: Path) -> dict | None`
  - `save_layout_cache(path: Path, cache_key: str, detected: dict[int, list[LayoutRegion]]) -> None`
  - `load_layout_cache(path: Path, cache_key: str) -> dict[int, list[LayoutRegion]] | None`
  - `save_ocr_cache(path: Path, cache_key: str, page_number: int, region_count: int, texts: list[str]) -> None`
  - `load_ocr_cache(path: Path, cache_key: str, page_number: int, region_count: int) -> list[str] | None`

- [ ] **Step 1: Write failing round-trip and invalidation tests**

Create `backend/tests/test_pipeline_artifacts.py` with:

```python
def test_layout_cache_round_trips_all_region_geometry(tmp_path: Path):
    path = tmp_path / "layout.json"
    detected = {
        1: [
            LayoutRegion(
                "table",
                (10.0, 20.0, 300.0, 400.0),
                0.97,
                crop_bbox=(8.0, 18.0, 302.0, 402.0),
                crop_mask_bboxes=((200.0, 200.0, 250.0, 260.0),),
            )
        ]
    }

    save_layout_cache(path, "layout-key", detected)

    assert load_layout_cache(path, "layout-key") == detected
    assert load_layout_cache(path, "different-key") is None


def test_ocr_cache_rejects_wrong_region_count(tmp_path: Path):
    path = tmp_path / "page-0001.json"
    save_ocr_cache(path, "ocr-key", 1, 2, ["first", "second"])

    assert load_ocr_cache(path, "ocr-key", 1, 2) == ["first", "second"]
    assert load_ocr_cache(path, "ocr-key", 1, 3) is None


def test_corrupt_cache_is_treated_as_missing(tmp_path: Path):
    path = tmp_path / "layout.json"
    path.write_text("{not-json", encoding="utf-8")

    assert load_layout_cache(path, "layout-key") is None


def test_atomic_write_leaves_no_temporary_file(tmp_path: Path):
    path = tmp_path / "nested" / "data.json"

    write_json_atomic(path, {"value": 1})

    assert json.loads(path.read_text(encoding="utf-8")) == {"value": 1}
    assert list(path.parent.glob("*.tmp")) == []
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_artifacts.py -v --basetemp backend/.pytest-tmp
```

Expected: FAIL because `app.pipeline.artifacts` and its functions do not exist.

- [ ] **Step 3: Implement the artifact module**

Use `hashlib.sha256`, `json`, `os.replace`, and a UUID-suffixed temporary sibling file. Serialize every `LayoutRegion` field, including `text`, `crop_bbox`, and `crop_mask_bboxes`. Make `read_json_cache` return `None` for missing, unreadable, non-object, or malformed JSON. Validate the cache key, page number, and region count before returning cached data.

- [ ] **Step 4: Run the focused tests and verify they pass**

Run the command from Step 2.

Expected: all four tests PASS; no temporary files remain.

- [ ] **Step 5: Verify the task checkpoint**

Run:

```powershell
git diff --check -- backend/app/pipeline/artifacts.py backend/tests/test_pipeline_artifacts.py
```

Expected: no output. Do not create an intermediate commit because the worktree already contains user-owned uncommitted changes.

---

### Task 2: Manifest-Aware PDF Rendering

**Files:**
- Modify: `backend/app/pipeline/pdf.py`
- Modify: `backend/tests/test_pipeline_adapters.py`

**Interfaces:**
- Consumes: `file_sha256`, `build_cache_key`, `write_json_atomic`, and `read_json_cache`.
- Produces:
  - `PdfRenderer.cache_version: str` with value `pdf-render-v2`.
  - `PdfRenderer.render(pdf_path: Path, output_dir: Path) -> list[RenderedPage]` unchanged externally.
  - `rendered/manifest.json` with source SHA-256, DPI, renderer version, cache key, and page metadata.

- [ ] **Step 1: Write failing renderer cache tests**

Add tests to `backend/tests/test_pipeline_adapters.py`:

```python
def test_renderer_reuses_valid_manifest_without_reopening_pdf(
    tmp_path: Path,
    monkeypatch,
):
    pdf_path = tmp_path / "fixture.pdf"
    _make_pdf(pdf_path)
    renderer = PdfRenderer(dpi=120)
    first = renderer.render(pdf_path, tmp_path / "rendered")

    def fail_open(*_args, **_kwargs):
        raise AssertionError("valid render cache must not reopen the PDF")

    monkeypatch.setattr("app.pipeline.pdf.pymupdf.open", fail_open)
    second = renderer.render(pdf_path, tmp_path / "rendered")

    assert second == first
    assert (tmp_path / "rendered" / "manifest.json").is_file()


def test_renderer_regenerates_after_manifest_corruption(tmp_path: Path):
    pdf_path = tmp_path / "fixture.pdf"
    _make_pdf(pdf_path)
    output_dir = tmp_path / "rendered"
    renderer = PdfRenderer(dpi=120)
    renderer.render(pdf_path, output_dir)
    (output_dir / "manifest.json").write_text("broken", encoding="utf-8")

    pages = renderer.render(pdf_path, output_dir)

    assert pages[0].image_path.is_file()
    assert json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_adapters.py -k "renderer_reuses or manifest_corruption" -v --basetemp backend/.pytest-tmp
```

Expected: the reuse test FAILS because the renderer currently opens the PDF and overwrites pages on every call.

- [ ] **Step 3: Implement manifest loading and atomic regeneration**

Compute the cache key from source SHA-256, DPI, and `cache_version`. Reuse only when the manifest key matches and every listed page image exists with the recorded dimensions. Render into the existing output filenames, then atomically replace `manifest.json`. On any invalid manifest condition, rerender and overwrite the manifest.

- [ ] **Step 4: Run renderer and layout adapter tests**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_adapters.py -v --basetemp backend/.pytest-tmp
```

Expected: all adapter tests PASS.

- [ ] **Step 5: Verify the task checkpoint**

Run:

```powershell
git diff --check -- backend/app/pipeline/pdf.py backend/tests/test_pipeline_adapters.py
```

Expected: no output.

---

### Task 3: Persisted Layout Analysis

**Files:**
- Modify: `backend/app/pipeline/layout.py`
- Modify: `backend/app/pipeline/pp_structure.py`
- Modify: `backend/app/pipeline/runner.py`
- Modify: `backend/tests/test_pipeline_runner.py`

**Interfaces:**
- Consumes: Task 1 layout cache functions and Task 2 rendered pages.
- Produces:
  - Cache version attributes on production layout analyzers.
  - `analysis/layout.json` under each translation directory.
  - `PaperTranslationPipeline._layout_or_detect(...)` internally returns `(detected, layout_cache_key)`.

- [ ] **Step 1: Write a failing second-run layout reuse test**

Add a runner test with a counting layout analyzer:

```python
def test_pipeline_reuses_saved_layout_on_second_run(client, tmp_path: Path):
    # Create a translation and one white rendered page as existing runner tests do.
    calls = 0

    class CountingLayout:
        cache_version = "counting-layout-v1"

        def detect(self, _page):
            nonlocal calls
            calls += 1
            return [LayoutRegion("text", (0, 0, 100, 100), 1.0)]

        def unload(self):
            pass

    pipeline = make_pipeline(layout_detector=CountingLayout(), ocr_engine=FakeOcr())
    pipeline.run(translation_id)
    assert calls == 1

    pipeline.run(translation_id)
    assert calls == 1
    assert (paper_dir / "analysis" / "layout.json").is_file()
```

Use one stable fake OCR class for both runs and set `cache_version = "fake-ocr-v1"`.

- [ ] **Step 2: Run the test to verify it fails**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_runner.py::test_pipeline_reuses_saved_layout_on_second_run -v --basetemp backend/.pytest-tmp
```

Expected: FAIL because layout is detected twice and `analysis/layout.json` does not exist.

- [ ] **Step 3: Implement layout cache orchestration**

Add stable `cache_version` attributes to `NativeLayoutExtractor`, `DocLayoutDetector`, and `PPStructureV3Analyzer`. In the runner, compute a source-PDF hash and layout key after rendering, load a valid layout cache, otherwise detect once, apply the existing embedded-page-text fallback, and atomically save the cache. Use a detector type-name fallback for injected test doubles.

- [ ] **Step 4: Run focused layout and runner tests**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_runner.py backend/tests/test_pp_structure.py backend/tests/test_pipeline_adapters.py -v --basetemp backend/.pytest-tmp
```

Expected: all selected tests PASS.

- [ ] **Step 5: Verify the task checkpoint**

Run:

```powershell
git diff --check -- backend/app/pipeline/layout.py backend/app/pipeline/pp_structure.py backend/app/pipeline/runner.py backend/tests/test_pipeline_runner.py
```

Expected: no output.

---

### Task 4: Per-Page OCR Artifacts and Incremental Block Persistence

**Files:**
- Modify: `backend/app/pipeline/runner.py`
- Modify: `backend/tests/test_pipeline_runner.py`

**Interfaces:**
- Consumes: `load_ocr_cache`, `save_ocr_cache`, the layout cache key from Task 3, and existing `TranslationBlock` persistence.
- Produces:
  - `analysis/ocr/page-0001.json`, `analysis/ocr/page-0002.json`, and so on.
  - `PaperTranslationPipeline._prepare_page(...)` internal method.
  - `PaperTranslationPipeline._save_page_blocks(...)` internal method.

- [ ] **Step 1: Write failing partial-failure and retry tests**

Add:

```python
def test_pipeline_persists_completed_ocr_page_before_later_page_failure(
    client,
    tmp_path: Path,
):
    # Two pages. OCR returns "First page"; page 2 raises "page two failed".
    with pytest.raises(RuntimeError, match="page two failed"):
        pipeline.run(translation_id)

    with session_factory() as session:
        blocks = list(session.scalars(select(TranslationBlock)))

    assert [block.source_text for block in blocks] == ["First page"]
    assert (paper_dir / "analysis" / "ocr" / "page-0001.json").is_file()
    assert not (paper_dir / "analysis" / "ocr" / "page-0002.json").exists()


def test_pipeline_reuses_cached_ocr_pages_on_retry(client, tmp_path: Path):
    # First run fails on page 2. Second run uses the same OCR class.
    assert retry_calls == [2]
    assert "First page" not in translator_sources
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_runner.py -k "persists_completed_ocr_page or reuses_cached_ocr_pages" -v --basetemp backend/.pytest-tmp
```

Expected: FAIL because blocks are not committed until all pages finish OCR and no OCR page artifacts exist.

- [ ] **Step 3: Refactor OCR into page transactions**

Load prior `(page_number, reading_order) -> (source_text, translated_text)` records before OCR. For each page, load cached text when valid; otherwise call the OCR adapter and save the page OCR cache immediately. Build the page records, copy compatible prior translations, delete and replace only that page's block rows, and commit before processing the next page. Carry completed records forward for Markdown assembly.

- [ ] **Step 4: Run the focused and existing retry tests**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_runner.py -k "ocr or retry or persists" -v --basetemp backend/.pytest-tmp
```

Expected: all selected tests PASS, including the existing translated-block retry test.

- [ ] **Step 5: Verify the task checkpoint**

Run:

```powershell
git diff --check -- backend/app/pipeline/runner.py backend/tests/test_pipeline_runner.py
```

Expected: no output.

---

### Task 5: Batched Xiaomi OCR with Sequential Fallback

**Files:**
- Modify: `backend/app/pipeline/ocr.py`
- Modify: `backend/app/pipeline/runner.py`
- Modify: `backend/tests/test_pipeline_adapters.py`
- Modify: `backend/tests/test_pipeline_runner.py`

**Interfaces:**
- Consumes: the per-page non-visual region list and visual exclusion boxes from Task 4.
- Produces:
  - `XiaomiOcrEngine.cache_version: str` with value `xiaomi-ocr-v2`.
  - `XiaomiOcrEngine.recognize_many(page_image: Path, regions: list[LayoutRegion], *, page: RenderedPage | None = None, exclude_bboxes: tuple[tuple[float, float, float, float], ...] = ()) -> list[str]`.
  - `XiaomiOcrEngine._generate_batch(crop_paths: list[Path], prompt: str) -> list[str]` as the test seam.
  - `PAPERTRANS_XIAOMI_OCR_BATCH_SIZE`, default `4`.

- [ ] **Step 1: Write failing ordering and fallback tests**

Add adapter tests using a subclass of `XiaomiOcrEngine` whose `_generate_batch` returns known values and records batch sizes:

```python
def test_xiaomi_ocr_preserves_region_order(tmp_path: Path):
    # Three regions; _generate_batch returns ["one", "two", "three"].
    assert engine.recognize_many(page_path, regions) == ["one", "two", "three"]


def test_xiaomi_ocr_falls_back_to_single_region_after_batch_error(
    tmp_path: Path,
):
    # Multi-region _generate_batch raises once; single-region calls return text.
    assert engine.recognize_many(page_path, regions) == ["one", "two"]
    assert engine.batch_sizes == [2, 1, 1]
```

Add a runner test where a fake OCR implements `recognize_many` and `recognize` raises if called:

```python
def test_pipeline_uses_ocr_recognize_many_for_page(client, tmp_path: Path):
    # Two text regions on one page.
    pipeline.run(translation_id)
    assert batch_calls == [[(0, 0, 100, 45), (0, 50, 100, 100)]]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_adapters.py backend/tests/test_pipeline_runner.py -k "recognize_many or region_order or batch_error" -v --basetemp backend/.pytest-tmp
```

Expected: FAIL because `recognize_many` and the test seam do not exist and the runner only calls `recognize`.

- [ ] **Step 3: Implement ordered batching and runner integration**

Create all OCR crops first, group requests by `batch_size`, set tokenizer left padding, pass `padding=True` to the processor, and decode the outputs in batch order. Catch batch exceptions only when more than one crop was submitted; clear CUDA cache, then retry each crop individually. Make `recognize` delegate to `recognize_many`. In the runner, use `recognize_many` when available and otherwise call `recognize` per region.

- [ ] **Step 4: Run adapter and runner tests**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_adapters.py backend/tests/test_pipeline_runner.py -v --basetemp backend/.pytest-tmp
```

Expected: all selected tests PASS.

- [ ] **Step 5: Verify the task checkpoint**

Run:

```powershell
git diff --check -- backend/app/pipeline/ocr.py backend/app/pipeline/runner.py backend/tests/test_pipeline_adapters.py backend/tests/test_pipeline_runner.py
```

Expected: no output.

---

### Task 6: Documentation and Full Regression

**Files:**
- Modify: `README.md`
- Verify: `backend/tests`
- Verify: `scripts/smoke_real_pipeline.py`

**Interfaces:**
- Consumes: all completed stages and cache artifacts.
- Produces: documented artifact layout, batch-size configuration, and verified end-to-end behavior.

- [ ] **Step 1: Add a failing documentation assertion test**

Add to `backend/tests/test_pipeline_artifacts.py`:

```python
def test_readme_documents_stage_cache_and_batch_setting():
    readme = (Path(__file__).parents[2] / "README.md").read_text(encoding="utf-8")

    assert "analysis/layout.json" in readme
    assert "analysis/ocr/" in readme
    assert "PAPERTRANS_XIAOMI_OCR_BATCH_SIZE" in readme
```

- [ ] **Step 2: Run the documentation test to verify it fails**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests/test_pipeline_artifacts.py::test_readme_documents_stage_cache_and_batch_setting -v --basetemp backend/.pytest-tmp
```

Expected: FAIL because the README does not document the new artifacts or setting.

- [ ] **Step 3: Update the README**

Document the staged artifact tree, automatic reuse behavior, `PAPERTRANS_XIAOMI_OCR_BATCH_SIZE`, and the fact that batch failures fall back to one region at a time.

- [ ] **Step 4: Run the complete backend suite**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' -m pytest backend/tests -v --basetemp backend/.pytest-tmp
```

Expected: every backend test PASSes with no warnings caused by the new cache or batching code.

- [ ] **Step 5: Run the real-model smoke test**

Run:

```powershell
& 'C:\Users\wh109\.conda\envs\paper2trans\python.exe' scripts\smoke_real_pipeline.py
```

Expected: the script prints `formula_markers=preserved`, creates at least one asset, and writes both `analysis/layout.json` and an OCR page cache. Run it a second time and confirm the render/layout/OCR stages reuse artifacts rather than rerunning inference.

- [ ] **Step 6: Final verification checkpoint**

Run:

```powershell
git diff --check
git status --short --untracked-files=all
```

Expected: no whitespace errors. Review status and do not revert or commit pre-existing user changes.
