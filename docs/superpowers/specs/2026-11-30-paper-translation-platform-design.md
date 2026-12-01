# Paper Translation Platform Design

## Intent

Build a local, single-user paper translation workspace around the models already
present in this repository:

- `Tencent-Hunyuan/Hy-MT3-7B` for translation.
- `xiaomi-research/Xiaomi-OCR-0` for OCR.
- `DocLayout-YOLO/doclayout_yolo_docstructbench_imgsz1024.pt` for page layout.

The platform accepts a paper URL, a server-local path, or an uploaded PDF. The
user chooses one of the languages supported by Hy-MT3 and creates a translation
job. Completed papers appear in a library, can be organized into custom nodes,
and can be read with the original PDF and translated Markdown shown together.

The translated paper is a newly typeset Markdown reading document, not a
pixel-identical PDF. It follows the paper's semantic reading order, preserves
figures and tables as source-image crops, and represents formulas as LaTeX.

## Goals

- Create translation jobs from a URL, upload, or server-local PDF path.
- Support every Hy-MT3 target language with searchable Chinese language names.
- Show persistent job status from ingestion through Markdown assembly.
- List all translated papers and organize them into user-created nodes.
- Move a paper to a node by dragging it in the library.
- Provide original, translated, and side-by-side reading modes.
- Render translated Markdown with responsive academic-document styling.
- Export the translated Markdown and its image assets as files.
- Keep all papers, job state, translations, and assets locally.

## Non-goals

- Recreating the exact original PDF layout, coordinates, or page breaks.
- Translating pixels inside figures, tables, or charts.
- Translating mathematical formulas.
- Multi-user accounts, cloud synchronization, or remote deployment hardening.
- Concurrent GPU inference. The local 24 GB GPU processes one paper pipeline at
  a time.
- Editing individual translation blocks in the first version.
- Reading a browser user's local filesystem path directly. Browser file access
  uses upload; server-local paths use an explicit backend path field.

## Product Experience

### Library

The first screen is the working library, not a landing page.

The left sidebar contains:

- `全部论文`
- `未归类` for papers without a node
- User-created one-level nodes such as `多模态`
- An add-node control

The main area contains:

- A compact new-translation form with an input-mode selector for URL, upload, or
  server-local path.
- A searchable target-language selector.
- A translation action.
- A list of paper cards or rows with title, source, target language, status,
  node, and creation time.

Drag-and-drop moves a completed or in-progress paper to another node. Dropping
on `未归类` clears its node. Each paper belongs to at most one node.

### Paper Detail

The detail screen uses a fixed header and a full-height reading surface.

The header contains:

- Title, target language, status, and node.
- A segmented control: `并排`, `原文`, `译文`.
- A retry action for failed jobs.
- An export action for completed jobs.

Reading modes:

- `原文`: embed the source PDF.
- `译文`: render the translated Markdown and image assets.
- `并排`: source PDF on the left and translated Markdown on the right.

On narrow screens, the segmented control remains available but the viewer shows
one pane at a time. Rendering raw HTML from Markdown is disabled.

### Job Feedback

The backend exposes durable job states:

`queued`, `downloading`, `rendering`, `layout`, `ocr`, `translating`,
`assembling`, `completed`, `failed`.

The client polls active jobs and displays the current stage, progress percentage,
and a concise failure message. Restarting the web server does not lose queued or
failed jobs; a worker resumes queued work.

## System Design

### Stack

- Python 3.12 virtual environment.
- FastAPI and Uvicorn for HTTP and static asset delivery.
- SQLite through SQLAlchemy for metadata and job state.
- PyMuPDF for PDF metadata, page rendering, and page-text fallback.
- DocLayout-YOLO for region detection.
- Xiaomi-OCR-0 for text-region recognition.
- Hy-MT3-7B through Transformers for block translation.
- React, TypeScript, and Vite for the client.
- React Router for library and detail routes.
- React Markdown for safe Markdown rendering.
- A lightweight drag-and-drop implementation using native browser drag events.

### Repository Layout

```text
backend/
  app/
    api/
    core/
    db/
    models/
    pipeline/
    schemas/
    services/
  tests/
frontend/
  src/
    components/
    features/
    lib/
    pages/
  tests/
data/
  papertrans.db
  papers/<translation-id>/
    source.pdf
    source.md
    translated.md
    assets/
docs/
```

`data/` is runtime state and is ignored by version control.

### Core Data Model

`Translation`

- `id`: UUID string.
- `title`: display title.
- `source_kind`: `url`, `upload`, or `local_path`.
- `source_value`: original URL, filename, or path.
- `source_pdf_path`: managed copy of the source PDF.
- `target_language_code`: Hy-MT3 code.
- `target_language_name_zh`: Chinese model name used in prompts.
- `target_language_name_en`: English model name.
- `node_id`: nullable custom-node reference.
- `status`: durable job state.
- `progress`: integer from 0 to 100.
- `error_message`: nullable.
- `created_at`, `updated_at`, `completed_at`.

`Node`

- `id`: UUID string.
- `name`: unique trimmed display name.
- `created_at`.

`TranslationBlock`

- `id`.
- `translation_id`.
- `page_number`.
- `reading_order`.
- `kind`: heading, paragraph, caption, reference, figure, table, or formula.
- `source_text`: nullable for image-only blocks.
- `translated_text`: nullable for image-only blocks.
- `asset_path`: nullable image crop.
- `bounding_box_json`.

The database stores block records for retries and diagnostics, while completed
Markdown is the durable reading artifact.

### Runtime Storage

All downloaded and generated files live under the translation's directory:

```text
data/papers/<translation-id>/
  source.pdf
  source.md
  translated.md
  assets/page-0001-region-0001.png
```

Paths from the database are resolved relative to the managed paper directory and
checked against directory traversal. Uploads are size-limited, and remote URLs
must use HTTP or HTTPS.

### Processing Pipeline

The worker processes one translation at a time.

1. **Ingest**
   - Upload: validate MIME type and PDF signature, then copy into managed storage.
   - Local path: resolve and validate an existing readable `.pdf` requested by
     the local user, then copy into managed storage.
   - URL: follow redirects with time and size limits. Support direct PDF links and
     arXiv abstract pages by resolving their PDF link. Reject responses that do
     not produce a valid PDF.
   - Derive a title from PDF metadata or document metadata, falling back to the
     filename and then the first OCR heading.

2. **Render**
   - Open the PDF with PyMuPDF.
   - Render pages to images at a configurable DPI, default 180.
   - Record page dimensions and source text when embedded PDF text is available.

3. **Detect layout**
   - Run DocLayout-YOLO per page with a confidence threshold.
   - Normalize detections into reading order.
   - Map classes into `title`, `heading`, `text`, `caption`, `figure`, `table`,
     `formula`, and `reference`.

4. **Recognize text**
   - Crop text regions and run Xiaomi-OCR-0.
   - Preserve paragraph boundaries and reading order.
   - Use embedded PDF text as a fallback when OCR confidence or output is empty.

5. **Preserve non-text regions**
   - Save figure and table regions as PNG crops.
   - Never send those crops to the translation model.
   - Table and figure captions are separate text blocks and are translated.
   - Convert inline formulas to Markdown LaTeX wrapped in `$...$`.
   - Convert display formulas to Markdown LaTeX wrapped in `$$...$$`.
   - Never send formula contents to the translation model.

6. **Protect non-translatable text**
   - Replace citation markers, URLs, DOIs, code identifiers, and formula spans
     with collision-resistant placeholders before translation.
   - Formulas are not translated; placeholders refer back to their `$...$` or
     `$$...$$` Markdown representation.

7. **Translate**
   - Translate only non-empty text blocks.
   - Use the official Chinese prompt form with complete target language names:
     `将以下文本翻译为{目标语言}，注意只需要输出翻译后的结果，不要额外解释：`
   - Split oversized blocks below the model context limit while preserving
     sentence and paragraph borders.
   - Persist translations block by block so a retry can skip completed blocks.
   - Restore every placeholder unchanged after translation. A block whose
     markers cannot be restored fails validation and is retried before assembly.

8. **Assemble Markdown**
   - Build semantic Markdown using the translated title and headings.
   - Insert source-image crops for figures and tables.
   - Insert formula LaTeX using `$...$` for inline formulas and `$$...$$` for
     display formulas.
   - Keep captions adjacent to their associated image.
   - Produce relative asset URLs in `translated.md`.
   - Write a short source markdown artifact for diagnostics and side-by-side
     comparison, but do not expose it as a primary reading mode.

9. **Finalize**
   - Mark the job complete only after the Markdown and assets are durable.
   - On failure, retain partial artifacts and a stage-specific error.

### Model Lifecycle

The worker lazily loads OCR and translation models. OCR and layout run first.
Before translation, unused OCR allocations are released as far as the runtime
allows. The translation model is kept loaded for subsequent queued translation
jobs and released during application shutdown.

If the machine cannot hold the required models concurrently, the worker performs
a full unload between OCR and translation. Runtime telemetry records available
GPU memory at startup.

### API

Primary endpoints:

- `POST /api/translations` with multipart upload or JSON URL/local-path payload.
- `GET /api/translations` with node and search filters.
- `GET /api/translations/{id}`.
- `PATCH /api/translations/{id}` for node assignment.
- `POST /api/translations/{id}/retry`.
- `GET /api/translations/{id}/source.pdf`.
- `GET /api/translations/{id}/translated.md`.
- `GET /api/translations/{id}/assets/{asset_name}`.
- `GET /api/nodes`.
- `POST /api/nodes`.
- `PATCH /api/nodes/{id}`.
- `DELETE /api/nodes/{id}`; deleting a node moves its papers to `未归类`.
- `GET /api/languages`.

The create endpoint returns immediately with a queued translation. Validation
errors do not create records. API action errors use consistent
`{code, message, field?}` JSON.

### Failure Handling

- Invalid, oversized, login-protected, or non-PDF URLs fail during ingestion.
- Corrupt PDFs fail during rendering.
- Missing model files fail before work starts and identify the expected path.
- Empty OCR blocks are skipped.
- A model generation failure retries once, then marks the current stage failed.
- Failed jobs are visible in the library with retry available.
- Worker startup recovers records left in active states by returning them to
  `queued` unless they exceed the retry limit.

## Language Handling

The backend owns a static catalog for all 102 Hy-MT3 languages, sourced from the
local model README:

- Code used by the UI and database.
- English model name.
- Chinese model name.

The client displays Chinese names and supports search by Chinese, English, or
code. Translation prompts always use the full localized language name expected
by Hy-MT3. The catalog includes previously supported standard languages, the
five Chinese minority-language/dialect entries, and all 64 newly supported
languages.

## Visual Direction

The application is a quiet, utilitarian research tool:

- Dense but organized library rows rather than large marketing cards.
- Neutral paper-and-ink base with restrained teal progress accents and a warm
  status accent.
- Compact top toolbar, stable sidebar width, and no nested decorative cards.
- Monospace metadata, readable serif Markdown body, and sans-serif controls.
- Clear active, queued, failed, and completed states.
- Visible drag targets and keyboard-accessible move actions.

## Testing and Acceptance

Automated checks:

- Unit tests for all 102 language mappings, URL resolution, safe paths, Markdown
  assembly, block splitting, and progress transitions.
- API tests with a fake pipeline covering create, list, detail, retry, node
  assignment, and delete-node behavior.
- Pipeline integration test with a small fixture PDF and fake OCR/translator.
- Frontend type checking, production build, and component tests for view modes,
  node drag/drop, and active job states.
- Browser smoke test at desktop and mobile widths.

Manual real-model acceptance:

- Translate a short multi-page paper to at least one target language on the local
  RTX 3090.
- Confirm headings, body order, and image crops appear in the Markdown.
- Confirm figure and table pixels are not translated.
- Confirm inline formulas use `$...$`, display formulas use `$$...$$`, and formula
  contents are not translated.
- Confirm all three reading modes work and exported Markdown opens with its local
  assets.

Definition of done:

- A user can submit URL, upload, and server-local PDF inputs.
- A queued job progresses to completed without losing state after an API refresh.
- The library, custom nodes, and drag/drop assignment persist across restarts.
- The detail page renders original, translated, and side-by-side modes.
- Completed output includes `translated.md` and its source-image assets.

## Approaches Considered

1. FastAPI + React/Vite + SQLite with local model workers. Selected because it
   supports a responsive reader, asynchronous progress, drag/drop, and direct
   integration with the existing Python model stack.
2. FastAPI + Jinja/HTMX + SQLite. Lower deployment complexity, but weaker
   interaction and less headroom for the document reader.
3. Tauri/Electron + Python sidecar. Better native file integration, but higher
   packaging and process-management cost than this local web workspace needs.

## Builder Decisions

- Custom nodes are one-level for the first version. A paper belongs to zero or
  one node; this matches the requested drag-to-folder behavior without imposing
  multi-label semantics.
- Original PDF and translated Markdown are the canonical artifacts. The
  intermediate source Markdown exists for diagnostics but is not a user-facing
  reading mode.
- Figures and complete tables are image crops. Captions remain text and are
  translated.
- Formulas are LaTeX rather than images: inline formulas use `$...$`, display
  formulas use `$$...$$`.
- Citation markers, URLs, DOIs, and code identifiers are protected with
  placeholders and restored verbatim after translation.
- The first version uses polling for active jobs instead of adding a streaming
  transport.
- No authentication is included because the intended deployment is local and
  single-user.
