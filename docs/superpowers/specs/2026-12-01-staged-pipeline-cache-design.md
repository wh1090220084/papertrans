# Staged Pipeline Cache Design

## Intent

Make paper translation resumable and faster without changing its user-facing
workflow. A paper must pass through these durable stages:

1. PDF rendering
2. Layout analysis
3. Xiaomi OCR
4. Block translation
5. Markdown assembly

The current order already matches this flow, but only translated blocks survive
a failure. Rendered pages, layout regions, and OCR output are recomputed on
every retry. Xiaomi OCR is also invoked once per text block, making OCR the
dominant runtime cost for typical papers.

## Goals

- Persist rendered-page metadata and layout analysis output.
- Persist OCR output by page and commit completed pages incrementally.
- Resume from the last valid stage after a failure, process restart, or manual
  retry.
- Batch Xiaomi OCR requests conservatively and fall back to single-region
  inference when batching cannot complete safely.
- Keep translation block persistence and final Markdown assembly behavior.
- Report stage progress in enough detail to distinguish page-level work.

## Non-Goals

- Changing the OCR or translation models.
- Replacing region-based OCR with whole-page parsing.
- Translating text inside figures or tables.
- Running multiple papers concurrently.
- Adding a new public artifact-download API in this change.

## Constraints

- The local RTX 3090 processes one paper at a time.
- Cache reuse must be invalidated when the source PDF or relevant stage
  implementation changes.
- A partially written cache file must never be treated as valid.
- Existing translation records and completed papers must remain readable.
- The running development server uses auto-reload; production edits will begin
  only after the design and implementation plan are approved.

## Approaches

1. **In-memory-only optimization**: keep earlier results in process memory and
   reuse models across stages. This reduces some repeated work but does not
   survive failures or restarts, so it does not address the observed retries.
2. **Durable stage cache plus conservative OCR batching**: save each stage under
   the paper directory, validate caches by input fingerprint and stage version,
   batch OCR by page, and fall back to single-region OCR on batching failure.
   This addresses both clean-run throughput and repeated work while preserving
   existing layout-to-block semantics.
3. **Whole-page Xiaomi parsing**: replace layout-region OCR with one model call
   per page. This may be faster, but it changes reading-order and visual-region
   handling and makes the saved layout analysis less directly authoritative.

Approach 2 is selected.

## Stage Artifacts

Everything lives under the managed paper directory:

```text
data/papers/<translation-id>/
  source.pdf
  rendered/
    manifest.json
    page-0001.png
  analysis/
    layout.json
  analysis/
    ocr/
      page-0001.json
  assets/
  translated.md
  source.md
```

`manifest.json` records the renderer version, DPI, source PDF SHA-256, and page
dimensions. `layout.json` records the source-PDF fingerprint, layout analyzer
version, and every region's kind, bounding box, confidence, crop geometry, and
mask geometry. Each OCR page file records the layout fingerprint, OCR engine
version, page number, and recognized source text for each text region.

Artifacts are written to a temporary sibling file and atomically replaced only
after serialization succeeds.

## Cache Validation

- Rendering is reused when the PDF hash, renderer version, DPI, page count, and
  page image files match the manifest.
- Layout is reused when the PDF hash and layout analyzer version match.
- OCR for a page is reused when the layout fingerprint, OCR engine version,
  page number, and region count match.
- Invalid or incomplete artifacts are ignored and regenerated.
- Translation reuse continues to require matching page, reading order, and
  source text so OCR changes cannot retain stale translations.

Cache versions are constants colocated with the production models. Implementers
must bump the relevant version after output-affecting changes.

## Pipeline Behavior

After rendering and layout are available, the runner loads reusable translated
blocks before OCR. For each page:

1. Load a valid OCR page artifact when available.
2. Otherwise collect all non-visual regions on that page.
3. Call `recognize_many` when the OCR engine supports it.
4. If a batch fails because of memory or processor constraints, clear cached
   inference state as needed and retry that page one region at a time.
5. Save the OCR page artifact atomically.
6. Upsert block records and commit before moving to the next page.

The OCR engine batches requests with tokenizer padding. The default batch size
is configurable and conservative, and ordering must always match the input
regions. Layout detector and OCR models are released before translation.

## Failure and Retry Semantics

- A failure never marks a partially written artifact as reusable.
- Successfully completed pages remain available to the retry.
- Every pipeline attempt starts at rendering, but valid render, layout, and OCR
  caches make earlier stages effectively no-ops.
- Progress remains monotonic within one attempt.
- Existing worker behavior remains: one automatic retry, then marked failed.

## Testing

Focused tests will prove:

- A second run reuses valid rendered pages and layout output.
- Corrupt or fingerprint-mismatched artifacts are regenerated.
- OCR output is committed after each completed page.
- A failure on a later page preserves earlier page OCR results.
- A retry does not call Xiaomi OCR for cached pages or translation for cached
  blocks.
- `recognize_many` preserves input ordering.
- Batch failure falls back to single-region recognition.
- Existing pipeline, API, and Markdown assembly tests continue to pass.

## Acceptance

- A failed OCR or translation job resumes without repeating completed pages.
- A repeated run on the same PDF stops before model inference for valid cached
  stages.
- The generated `layout.json` and `analysis/ocr/page-*.json` files are
  inspectable and contain no transient image blobs.
- A small real-model smoke run completes with OCR batching enabled and produces
  the same Markdown structure as the single-region path.
