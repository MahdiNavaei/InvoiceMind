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
