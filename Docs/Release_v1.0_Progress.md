# Release v1.0 progress ledger

## Checkpoint: evidence-backed extraction and export gate

Branch: `release/invoicemind-v1.0`
Base: `80cbc1efe788ea80c1befde930de28e897839b4c`

### Changes committed

- Removed extraction defaults sourced from filename, locale, current date, arithmetic, and generic vendor labels. Missing values now remain null.
- Removed filename/hash pseudo-OCR and its fixed 0.74 confidence. If plain-text reading or Tesseract produces no source text, OCR reports unavailable with zero confidence.
- Explicitly labeled the current invoice2data/rule path as deterministic and uncalibrated. The selected model route is not represented as an invoked model; extraction confidence remains zero until a calibrated provider is wired.
- Replaced generic page evidence assigned to every field with per-field source-line quotes. Review policy now checks that evidence quotes contain the field value and requires evidence for subtotal, tax, and total.
- Stopped the run pipeline when OCR has no source text. Review-required runs do not write export summary artifacts, and the export endpoint rejects any run without an approved decision.
- Added regression tests for missing OCR, absent invoice values, source-line evidence, review policy evidence gates, and export rejection.

### Verification

- GitHub Actions CI run **#18** on head `70e6f8c914f1dd9dbce527a662fc3a6e1ca4e44e`: overall success. Backend unit/integration suite: **47 passed, 1 warning** (Starlette TestClient deprecation); frontend install, dependency audit, typecheck, and tests passed; performance smoke passed.
- Python dependency audit initially surfaced `pytest 8.4.2` / `PYSEC-2026-1845` (fixed in `pytest>=7,<10`); the subsequent audit reported **no known vulnerabilities**. This is the CI check's dependency scope, not a complete security review.
- First CI attempt had six failures; after correcting the keyword collision, evidence gate, direct-call test setup, and fail-closed integration expectations, the suite passed.
- Live OCR/model provider acceptance, PDF page parsing, and real-document benchmark coverage remain unverified. This patch does not claim a live LLM/VLM provider is integrated.

### Next gates

1. Inspect CI results and fix any failures on this branch.
2. Have Yara independently review the evidence and runtime behavior.
3. Continue the remaining P0 work (provider-backed extraction, document parsing, auth/tenant and review workflow, deployments) before calling the project release-ready.


## Checkpoint: source-aware document extraction

### Changes committed

- Added bounded multi-page text PDF extraction with per-page text and page dimensions through pypdf. Encrypted, oversized, empty, image-only, malformed, or textless-page PDFs fail explicitly; PDF rasterization is not implemented.
- Added configured Tesseract OCR for images with a timeout and pixel limit. Word-level OCR confidence and bounding boxes are recorded; runtime availability of the Tesseract executable and the configured `eng` / `fas` trained data has not been verified here.
- Added deterministic extraction for explicitly labeled source fields, Persian/Arabic digit normalization, Jalali/Gregorian calendar labeling, Decimal string monetary values, and separate currency code and unit. Mixed or unclear currency remains null.
- Added opt-in local Ollama and loopback OpenAI-compatible text providers with bounded requests, strict JSON schema, no redirects, source quote and character-span validation, and explicit provider/model metadata. Default remains deterministic; no live model request was run. Image VLM inference is not implemented.
- Connected the orchestrator to preserve source pages and fail the extraction stage when configured inference is unavailable or invalid. Review evidence now requires a page and text-span region, and currency unit is required by the default policy.
- Added mocked synthetic source tests for multipage PDF page provenance and image OCR metadata; added regression cases for missing OCR/amount, unsupported format, Jalali/toman, and mixed currency. These are fixture/mocked tests, not real OCR or provider acceptance tests.

### Verification and limitations

- No local test execution was available in this connector-only work session. The preceding extraction commit contained a duplicate function declaration; it was fixed before this checkpoint. CI for the current branch head must confirm importability and test results.
- The PDF regression mocks the pypdf reader boundary and checks page provenance; it does not exercise a real generated PDF file. The OCR regression mocks Tesseract output and does not establish installed engine or language data.
- Live Ollama/OpenAI-compatible inference, real Persian/English OCR, image-only PDF OCR, XLSX ingestion, calibrated extraction confidence, and a real-document benchmark remain unverified or unsupported. No accuracy or release-readiness claim is made.
- The GitHub contents API was used because the available connector did not expose a base tree SHA for batched Git object assembly. This resulted in sequential fast-forward file commits rather than one bundled commit.

### Next gates

1. Confirm GitHub Actions for the latest head and fix regressions based on the actual run.
2. Have Yara independently verify with a disposable runtime and real synthetic PDF/image fixtures where OCR dependencies are available.
3. Continue the requested account/session and reviewer correction workflow package.
