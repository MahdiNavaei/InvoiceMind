# Release ledger

## Checkpoint — OCR transport, sessions, and review gate

- Branch: `release/invoicemind-v1.0`
- Checkpoint commit before ledger update: `032ab7359050e957880fd45f85248067b8a22172`
- Based on: `38de3cbff062fb72d59fc688de15cb3a8ac8275a`
- Draft PR: #1 (not merged)

### Implemented

- Tesseract checks installed language packs before OCR. Missing requested languages are reported as degraded, with the effective and missing language sets; a degraded OCR run is routed to review.
- Local Ollama/OpenAI-compatible calls disable ambient proxies and redirects, stream with a configured response byte cap, and require complete output and exact requested model identity.
- Replaced hardcoded application accounts with database-backed users, PBKDF2-SHA256 password hashes, signed database-revocable sessions, configurable bootstrap accounts, and tenant-scoped user creation.
- Added reviewer correction/approval/rejection revisions with reason, actor, expected revision, and exact quote span validation. Exports require the latest persisted revision to be explicitly approved.
- Tenant-filtered audit event listing. Updated integration fixtures to use explicit disposable accounts; load tests now require an environment-provided password, supplied only by the CI perf job.

### Verified

GitHub Actions run #85 at `032ab7359050e957880fd45f85248067b8a22172` completed successfully:

- Backend: 63 passed, 1 warning.
- Python dependency audit: no known vulnerabilities found.
- Frontend: install, typecheck, tests, and Node dependency audit passed.
- Performance smoke: upload and run-lifecycle scenarios passed.

The successful run confirms automated tests and synthetic CI flows only. It does not establish live provider inference or Persian OCR availability.

### Remaining checks and limits

- Available Tesseract packs depend on the deployment host. The prior independent runtime observation found only `eng` and `osd`; Persian OCR remains unverified there and is explicitly degraded when `fas` is requested but absent.
- Live Ollama/OpenAI-compatible model execution was not performed; no remote provider calls were made.
- Automated tests cover logout revocation, password hashing, cross-tenant document/run/review/export denial, and the approval-only export gate. Full persistent correction → approval → export API flow, concurrent reviewer race behavior, and tenant-scoped audit event assertions still need dedicated end-to-end coverage.
- Local image OCR has an English synthetic test. Scanned/image-only PDFs, XLSX extraction, and Persian OCR remain unsupported or unverified and must not be presented as working capabilities.
- Do not merge or create a release until Yara’s independent review and the remaining release gates are complete.

### Next work package

Add persistent reviewer workflow end-to-end tests (evidence correction, stale revision conflict, approval, subsequent correction invalidating export, rejection, and tenant audit isolation). Then inspect deployment bootstrap and upload-format boundaries. Keep the PR draft.


## Checkpoint — reviewer evidence and authenticated UI

- Starting head: \`ca120c41a79bd98841792998a8a3beee3b57c3bb\`
- Fixed regex escaping in field-aware correction validation so supported labeled values can pass while spoofed substrings and wrong-field evidence remain rejected.
- Rebuilt the synthetic text-PDF fixture with actual newline bytes and valid xref/trailer layout; the prior fixture encoded literal backslash-n sequences and caused PDF parsing failure.
- Fixed the login page navigation syntax error with a plain path concatenation.
- Regression coverage includes false evidence for money/vendor/currency, critical approval evidence and amount arithmetic, and synthetic PDF correction → stale revision rejection → approval → export → later correction invalidating export → rejection.
- Verification is pending GitHub Actions for the resulting commit. Prior CI at \`ca120c4\` failed (4 backend tests and frontend TypeScript syntax); no pass is claimed here.
- Further gates remain: tenant-scoped audit proof, concurrent correction/approval race, frontend browser journey/screenshots and mobile/RTL visual review. Persian OCR and live inference remain unverified.


### Follow-up from CI run #107

The frontend job passed at commit \`67a3c92a529df2abcdbb00facb15db22c61fb6bb\` (TypeScript and 2 frontend tests). Backend was \`66 passed, 2 failed\`: the Farsi currency label parser did not allow the phrase between label and colon, and the approval flow revealed that the synthetic fixture did not explicitly correct every critical field before approval. Both are corrected in the next commit; CI is pending and must be checked before considering this package verified.


### Tenant audit assertion

The cross-tenant lifecycle regression now also proves that a tenant B auditor cannot see tenant A's run audit events. CI run #108 passed 68 backend unit/integration tests and frontend TypeScript plus 2 frontend tests; performance smoke is still pending at this checkpoint.


## Checkpoint — browser journey and mutation protection

Starting from verified head \`0bcdf689dabcb4fdc96183db464c2f4c36cccd6c\`.

- Added same-origin and Fetch Metadata checks to login, logout, upload/run, cancel/replay, review, and quarantine reprocess mutations.
- Added streaming body caps for login/action/review JSON and size/declared-length checks for browser uploads.
- Added a Chromium Playwright acceptance flow against a fresh SQLite DB/storage and disposable bootstrap users. It covers protected and expired sessions, login/logout, cross-origin login/logout/upload/review rejection, oversized login, synthetic PDF intake, run inbox, source view, correction, stale revision conflict, approver role, export invalidation after a new correction, read-only viewer, cross-tenant proxy denial, keyboard traversal, EN LTR and FA RTL layouts, and 1440/1024/390 viewport screenshots.
- The workflow now builds and starts the production Next frontend, runs the browser journey against the actual API, and uploads synthetic-only screenshots as a 14-day CI artifact.

Pending: CI must execute the production build/browser job. The browser evidence does not certify visual contrast by an automated WCAG audit or live model/Persian OCR. A true two-request concurrent revision race test remains a follow-up.


### Browser job startup result

CI run #111 passed backend tests, frontend typecheck/unit tests, and performance smoke. The browser acceptance job did not start Chromium because npm failed while installing Playwright with \`--package-lock=false\`; no browser interaction or screenshot was produced. The install command has been changed to use npm's normal lockfile resolution and run #112 is the verification attempt.


### Browser journey: native-origin requirement

CI run #112 successfully installed Chromium and built the production frontend, but the browser journey stopped at its oversized-login assertion. The test used Playwright's API request client with a fabricated origin header, which the Next route treated as cross-origin and correctly rejected before evaluating body size. The body-size case now uses a real same-origin browser fetch; the cross-origin case remains a separate API-client assertion. No screenshots were produced in run #112.


### Browser journey: same-origin origin resolution

CI run #113 passed backend/frontend/performance smoke but the browser body-size assertion still received a 403 on an ordinary browser POST. The CSRF guard compared the browser Origin to Next's reconstructed request URL origin, which can differ behind the frontend host adapter. The guard now compares the Origin host and protocol with the incoming Host and request protocol, while retaining the Fetch Metadata same-origin check. Run #114 will verify the actual browser flow.


### Browser origin test coverage refinement

A same-origin body-size check sent through Chromium was rejected by the CSRF guard before body parsing, while cross-origin rejection was expected. The bounded streaming reader is now covered with direct NextRequest unit cases for declared and streamed over-limit bodies; the browser journey retains real same-origin login/logout/upload/review requests and a separate foreign-origin rejection check.


### Tenant-scoped inbox follow-up

The browser exposed that a Reviewer could not list runs because the old page depended on an Auditor-only endpoint. The runs inbox now reads the tenant-filtered database run list directly; the API is role-scoped and bounded to 500 rows. The tenant isolation integration test also asserts that another tenant's run list omits the run. This regression is included in CI #115; browser execution for #115 was still underway at checkpoint time.


### Browser journey: review selector

CI run #116 passed production build and the inbox listing flow, then the browser script failed because the generic Field label matched two controls. The script now targets the review field by its unique accessible control id; the visible label remains in the UI.


### Browser journey: asynchronous source readiness

CI run #117 completed the production build and intake/inbox checks, then timed out because the detail page rendered before background extraction had written source artifacts. The browser flow now reloads the actual detail route while the background run completes, then asserts the source text is present before attempting a correction. No screenshot was produced in #117.


### Browser journey: wait before server rendering

CI run #118 confirmed the first detail page was sometimes rendered before the asynchronous worker wrote OCR/source artifacts; reloading that page was unreliable under the test run. The test now polls the isolated backend source endpoint with the disposable reviewer session before opening the detail page. The visual review itself still runs through the browser, and the UI must render the already-produced source text before correction.


### Browser journey: diagnose detail navigation

CI run #119 passed backend/frontend/performance and confirmed source evidence was produced. The UI navigation after the inbox step then failed to render the review heading. The next run logs the final URL and visible page text on this failure to distinguish a login redirect, missing run, or render error.


### Browser journey: client exception diagnostics

CI run #120 reached the correct synthetic run detail URL and found a client-side application exception after the source readiness and inbox steps. The next run reports browser console and page-error stack details to identify and fix the component crash. No screenshot was generated in #120.


### Run detail crash fixed

CI run #121 reported React error #31 on the real synthetic invoice detail page. The decision version table rendered the nested configuration hash object as a React child. Run detail now serializes non-scalar metadata values into readable JSON text before rendering version/threshold table cells. This is a product bug found by the browser acceptance journey; run #122 will recheck the full flow.


### Cross-origin review test

CI run #122 reached review and approval, then the cross-origin review assertion observed 401 because the review proxy checked for a session before applying its origin guard. The review route now rejects cross-origin requests before session lookup, consistently returning 403 for a forged origin. The test remains unauthenticated in the API client, so it exercises the origin guard directly. The detail, evidence, and correction portions ran before this assertion; approval/export and screenshots remain unverified.



### Critical-field browser journey correction

CI run #123 built the production frontend and passed backend tests, frontend typecheck/unit tests, security audits, and performance smoke. The browser flow reached source evidence, the reviewer correction, origin rejection, and stale-revision check, then correctly failed approval because the test had supplied evidence for only the vendor field. The journey now corrects invoice number, date, total, currency, and unit through the reviewer UI before the separate approver session. Expected revision numbers were updated through approval and the post-approval correction. CI must rerun at the new head; approval/export and screenshots are not yet verified. Concurrent race behavior and automated accessibility contrast checks remain open.


### Approval/export journey and mobile overflow

CI #125 reached and passed the real synthetic PDF correction flow, stale revision conflict, separate approver approval, approved export, post-approval correction invalidation, and preceding security/session checks. It then found a 3,251 px document width on the 390 px review-detail screenshot. Responsive single-column grid tracks and long code wrapping were tightened in the next change. CI must rerun to verify mobile and Persian layouts; no screenshots are considered accepted until the complete browser job passes. Exact concurrent reviewer race, keyboard coverage beyond the login path, and contrast audit remain open.


CI #127 confirmed the responsive layout no longer overflows at the mobile review screenshot and reached the cross-tenant proxy check. That assertion used a tenant-B Viewer, whose lack of review-list permission correctly returned 403 before tenant lookup could be demonstrated. The disposable tenant-B account is now a Reviewer so the same endpoint exercises the tenant boundary and can assert the backend's 404. Re-run remains pending.


### Browser journey verification — CI #129

At head `f0dd7a7e912d822186ab9498d5e406aa29a972c0`, GitHub Actions CI #129 passed backend tests, frontend tests/typecheck, performance smoke, and production browser E2E. The E2E used the isolated SQLite/storage fixture and synthetic PDF; it exercised login/logout, protected/expired session redirects, upload and inbox, source evidence, reviewer correction, stale revision conflict, approver approval, export, post-approval correction invalidation, cross-origin mutation rejection, cross-tenant reviewer proxy denial, read-only role, keyboard login focus, and viewport overflow checks. It generated the screenshot artifact `invoicemind-browser-e2e-screenshots` (1,792,977 bytes, 14-day retention, SHA-256 `d1891175a98e6c87ad3c2ad7f10d4fd98ea34f04976cfb4bb4bb61397803d122`) for English 1440/1024/390 and Persian 390 views.

A concurrent correction race is now added: two same-revision requests use an exact quote/span read from the rendered source and must yield one 200 and one 409. Verification is pending at the new head. The screenshot evidence does not include an automated contrast audit; live Persian OCR and live model inference remain untested.


CI #132 ran the new concurrency assertion but both requests were rejected with 403 by the frontend CSRF guard: Playwright's standalone API request did not carry browser same-origin metadata. The race test now issues both concurrent requests from the logged-in page's same-origin `fetch`, preserving CSRF protection while exercising revision concurrency. Browser and concurrency verification are pending.


### Concurrent review and browser screenshots — CI #134

At code head `ac217d9da241f6e383dcfdc80218ffe7c6f293a2`, CI #134 passed all four jobs: backend tests and Python dependency audit, frontend typecheck/unit tests and Node dependency audit, performance smoke, and the production Chromium browser journey. The same-origin concurrent correction test produced exactly one success and one 409 conflict. All browser steps passed, including mobile overflow, cross-tenant reviewer proxy denial, approval/export/invalidation, and EN/FA screenshots.

The CI artifact `invoicemind-browser-e2e-screenshots` is available through 2027-01-12, 1,812,452 bytes, SHA-256 `75e21cbdc6506b653c1e5661b06f2cbd1500c20769bce2e5c1bbb6fe3682b693`. It contains synthetic-only screenshots generated for English desktop/tablet/mobile and Persian mobile views. This validates responsive widths, not a contrast audit or human visual review.

Remaining in this package: independent visual/contrast review, production deployment/readiness gates, live Persian OCR/model provider acceptance, and any native browser proof beyond the keyboard-login focus step. The PR remains draft for Yara's review.


## Checkpoint — tenant-scoped duplicate review

Verified code head: `af421a3d13a18a964d3d909c362cca15ff22c408`; repository currently uses the renamed GitHub path, with product names and UI labels unchanged.

- Accepted uploads now record SHA-256 in an additive tenant-scoped fingerprint table. Duplicate signals compare exact hashes and normalized vendor/invoice-number pairs only within the caller's tenant. Date, currency/unit, and finite Decimal totals are shown as match/difference/unknown evidence. No fuzzy threshold, auto-merge, auto-rejection, or payment action is used.
- Incomplete identity/hash coverage is explicit (`INSUFFICIENT_DATA` or `COMPARISON_LIMITED`). The comparison window is capped at 500 recent extracted runs; the UI surfaces the limit. A fingerprint over the current candidate evidence and missing-hash scope makes an earlier disposition stale when the compared scope changes.
- Reviewer `DUPLICATE_DISMISS` and `DUPLICATE_CONFIRM` actions use existing versioned review revisions, reason/actor audit, and expected-revision conflict handling. Approval and export require a current dismissal when a potential match or limited comparison exists; a confirmed duplicate remains blocked. Reviewer disposition never silently changes financial values.
- The inbox shows bilingual potential match counts. The detail workbench shows candidate run links, normalized match basis, and date/currency/amount comparisons in English and Persian.

GitHub Actions CI #160 passed at the code head above: backend `78 passed, 1 warning`, Python dependency audit reported no known vulnerabilities, frontend typecheck/unit tests and Node audit passed, performance smoke passed, and production Chromium E2E passed. The browser flow verified same-vendor/invoice-number comparison with differing date/amount, approval blocked until reviewer disposition, concurrent disposition requests yielding one success and one 409, confirmed-duplicate state, cross-tenant duplicate endpoint 404, and tenant inbox isolation.

Synthetic-only screenshots: artifact `invoicemind-browser-e2e-screenshots` (1,985,025 bytes, SHA-256 `ba03c1d61f6803953f33e5010124066037ff900f4685a9592a6f33b756d7ce5b`, retained through 2027-01-12) in [CI #160](https://github.com/MahdiNavaei/NavaInvoiceProof/actions/runs/52549011128).

Limits: exact content hashes are unavailable for uploads predating this feature, and the detector examines at most the latest 500 runs. Those cases are flagged for reviewer disposition and cannot be described as clean automated non-matches. This does not establish fraud, accounting accuracy, live provider inference, Persian OCR, production readiness, or a contrast audit. The PR remains draft for independent review.


## Checkpoint — exact duplicate keys and Dibiran identity

- Date comparison now parses delimited calendar dates before normalization, requires an explicit calendar, validates Gregorian dates, bounds Jalali dates, and leaves malformed or ambiguous values unknown. Persian digits normalize consistently.
- Duplicate amount keys use bounded exact Decimal tuple canonicalization rather than context-rounded normalization. Invalid values and extreme exponents are unknown; distinct large fractional values remain distinct.
- Added regression cases for January 11 versus November 1, malformed/mixed separators, explicit Jalali dates and Persian digits, large distinct decimals, and invalid/unbounded values. Removed a duplicated appended copy of this test block. Added approval regression proving missing identity and absent hash cannot bypass the incomplete-invoice gate.
- Updated user-facing product identity to Dibiran (دبیران) and the subtitle “Intelligent Invoice Processing & Review”. Preserved `INVOICEMIND_*` environment names, API paths, database/storage compatibility names, package identifiers, and the historical v0.3.0 tag.
- Updated export eligibility copy to require latest explicit approval and current duplicate disposition; run detail labels configured version metadata as not proof of model invocation. Persian operational labels now translate surrounding UI while preserving technical status and reason codes. Mobile tables wrap long values and navigation uses a compact layout.
- This checkpoint does not establish a live model call, Persian OCR, provider accuracy, deployment readiness, name/trademark clearance, or release approval. Verify consolidated GitHub Actions and synthetic browser screenshots before reporting acceptance.


## Checkpoint — user-provided PO and receipt reconciliation

- Added deterministic three-way matching from reviewer-submitted structured purchase-order and goods-receipt records to extracted invoice lines. Match keys are exact normalized descriptions; quantities and money use bounded Decimal parsing with no currency/unit conversion. Repeated or missing identities/evidence remain insufficient rather than being guessed.
- Reconciliation is explicit and versioned using the existing review revision table; submitted PO/receipt records, comparison results, SHA-256 input and invoice snapshot fingerprints, reviewer actor/reason, and status are retained in the tenant-owned run revision. Corrections mark required reconciliation stale. Explicitly required reconciliation must be current and FULL_MATCH for approval; no payment action or automatic data import is performed.
- Reviewer workbench accepts structured PO and receipt JSON, labels both as user-provided, and shows full/partial/mismatch/insufficient line outcomes in English and Persian. This input form is not ERP connector support.
- Added service regressions for full, partial, mismatch, missing receipt, missing line evidence, currency/reference mismatch, and approval blocking. Added review role, tenant-not-found, and stale revision conflict checks.
- Verify CI before treating this checkpoint as tested. Live ERP ingestion, source-file attachment for PO/receipt records, exception approval, and provider-produced line-item evidence remain unverified or deferred.
