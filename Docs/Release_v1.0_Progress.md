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
- Added configured Tesseract OCR for PNG, JPEG, and BMP with a timeout and pixel limit. Word-level OCR confidence and bounding boxes are recorded. Image dimensions are read from bounded standard-library header parsing; no Pillow dependency is installed. Runtime availability of the Tesseract executable and configured `eng` / `fas` trained data has not been verified here.
- Added deterministic extraction for explicitly labeled source fields, Persian/Arabic digit normalization, Jalali/Gregorian calendar labeling, Decimal string monetary values, and separate currency code and unit. Mixed or unclear currency remains null.
- Added opt-in local Ollama and loopback OpenAI-compatible text providers with bounded requests, strict JSON schema, no redirects, source quote and character-span validation, and explicit provider/model metadata. Default remains deterministic; no live model request was run. Image VLM inference is not implemented.
- Connected the orchestrator to preserve source pages and fail the extraction stage when configured inference is unavailable or invalid. Review evidence now requires a page and text-span region, and currency unit is required by the default policy.
- Added a generated, real synthetic two-page PDF text-layer fixture and a synthetic PNG whose Tesseract TSV result is mocked. Regression cases cover page provenance, image bounding boxes, missing OCR/amount, unsupported format, Jalali/toman, mixed currency, and local-provider request/schema boundaries. OCR and live provider behavior remain unverified.

### Verification and limitations

- GitHub Actions CI run **#51** on code head `585584556d6e8b000dd3108037e41267ef8e28b6`: overall success. Backend: **58 passed, 1 warning** (existing Starlette TestClient deprecation); Python dependency audit: **no known vulnerabilities found**; frontend install/audit/typecheck/tests passed; performance smoke passed. This used GitHub hosted runners, not a local run.
- The PDF regression exercises a generated PDF file and page extraction. The OCR regression mocks Tesseract output and does not establish installed engine or language data.
- Live Ollama/OpenAI-compatible inference, real Persian/English OCR, image-only PDF OCR, TIFF/WebP OCR, XLSX ingestion, calibrated extraction confidence, and a real-document benchmark remain unverified or unsupported. The configured providers accept extracted text, not image VLM inputs. No accuracy or release-readiness claim is made.
- An initial CI run exposed a missing currency-unit test fixture; the fixture was corrected. An audit then identified Pillow as a transitive dependency of pytesseract and reported CVE-2026-137940. The fix release was not available in the runner index, so the Python OCR wrapper and Pillow dependency were removed; direct Tesseract TSV parsing passed the final audit. The GitHub contents API did not expose a base tree SHA for batched Git object assembly, resulting in sequential fast-forward file commits.

### Next gates

1. Confirm GitHub Actions for the latest head and fix regressions based on the actual run.
2. Have Yara independently verify with a disposable runtime and real synthetic PDF/image fixtures where OCR dependencies are available.
3. Continue the requested account/session and reviewer correction workflow package.


## Checkpoint: PO and goods receipt allocation hardening

- Reconciliation now rejects repeated invoice descriptions as ambiguous instead of allowing multiple rows to consume the same PO/receipt line.
- Receipt references to a line number absent from the supplied PO return insufficient evidence. Quantities must be positive for PO and invoice lines; monetary and receipt values cannot be negative. Number strings accept plain decimals or correctly grouped thousands only.
- The deterministic parser recognizes the deliberately narrow labelled invoice row format Item: … | Quantity: … | Unit Price: … | Amount: … and records source-page text quotes for every parsed field. Explicit rows that do not conform are retained as parse blockers; reconciliation cannot report a full match when such blockers exist.
- The review workbench now has bilingual, labelled entry fields for PO references/currency/units and PO/receipt lines, with add-row controls and a visible reviewer-entered-source label. No PO or receipt is generated or asserted to be ERP verified.
- Added regression coverage for repeated allocation, malformed/negative quantities and amounts, unknown receipt lines, valid exact matches, mismatches, and extracted line-item provenance. The production browser journey now uses a synthetic text PDF and exercises incomplete reconciliation, blocked approval, exact matching, approval/export, and English/Persian screenshots.
- Limits: records remain manually entered; no PO/receipt document import, ERP verification, cumulative prior-invoice assurance, exception approval, payment initiation, live model, or Persian OCR is established. Matching is a deterministic reviewer aid and does not establish fraud or receipt truth.

## Checkpoint: reproducible frontend dependency security remediation

- On the previously verified `fe583b6` release-branch checkpoint, actual `npm audit --omit=dev --json` reported 7 production dependency advisories (2 moderate, 4 high, 1 critical); full `npm audit --json` reported 13 (1 low, 3 moderate, 6 high, 3 critical). The prior CI audit was non-blocking, so its successful status did not establish a clean dependency audit.
- Updated Next.js from 16.1.6 to 16.5.3 (supported Node >=20.9), generated the lockfile with npm's normal package resolver and non-forced audit fix, and pinned Playwright 1.66.1 as a test-only dependency. The resolved package URLs use the official npm registry with integrity fields; no package signatures or complete supply-chain attestation are claimed.
- Fresh `npm audit --omit=dev --json` and `npm audit --json` both reported **0 advisories** at the time of resolution. Independent local `npm ci`, TypeScript typecheck, 5 frontend tests and Next.js 16.5.3 production build passed. Audits are time-specific and do not establish absence of unknown vulnerabilities.
- CI installs now use `npm ci`; production and full Node high/critical audits are blocking. The browser test uses the locked Playwright dependency, rather than installing an undeclared package. The exact branch CI and browser journey must still pass before release.


## Verified local-preview checkpoint

Software head `7ddcd5eecb7443550d3d6d8bbbff82fdad072b6c`: [CI #183](https://github.com/MahdiNavaei/Dibiran/actions/runs/52567161519) passed all four jobs including the blocking Node audits, Python audit, production Chromium and performance smoke. Independent verification re-ran 102 backend tests in fresh isolated data, successfully migrated a fresh SQLite database, started backend readiness on loopback, created a dedicated synthetic admin, authenticated and confirmed unauthenticated identity requests are rejected. The screenshot ZIP was independently verified against SHA-256 `bdbb20f874a13d08b3b3f89a52b566707a0abb04243ebddb17ca682d2766bbbc`; the README crops are from the actual synthetic English browser journey. The Persian locale retained the reviewer-entered PO reference after navigation. Required reconciliation checks labelled document amounts, total arithmetic, evidenced line sum, one-to-one item matching, receipt allocation and explicit approval/export. No full production readiness, live-model inference, Persian OCR quality, financial accuracy benchmark or ERP/payment integration is claimed.
