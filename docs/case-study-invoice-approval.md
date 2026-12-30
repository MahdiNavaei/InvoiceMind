# When an invoice looks valid, but approval should still be blocked

**Reproducible local laboratory case · Dibiran v1.0.0-preview**

A supplier invoice can contain plausible amounts and a correctly extracted vendor name while still lack proof that the goods were received, or duplicate an invoice already in the review queue. Extracted data alone is not financial approval.

This is why accounts-payable controls distinguish invoice extraction, purchase-order/receipt matching, duplicate review, and authorization. See the [Washington State Auditor's Accounts Payable Guide](https://sao.wa.gov/sites/default/files/2023-05/Accounts-Payable-Guide.pdf) and [Microsoft's invoice matching overview](https://learn.microsoft.com/en-us/dynamics365/finance/accounts-payable/accounts-payable-invoice-matching/).

## The controlled scenario

We ran the published [v1.0.0-preview](https://github.com/MahdiNavaei/Dibiran/releases/tag/v1.0.0-preview) source (commit `e46e69e4982fb0861e684c8584c8dbb44eb41260`) against a newly migrated local SQLite database. The production Next.js build and FastAPI backend were started on loopback; a real headless Chromium browser exercised the workflow. The test documents, organization, identities, reference numbers, and amounts are synthetic. No external model was invoked.

| Field | First invoice | Potential duplicate |
| --- | --- | --- |
| Vendor | Example Supply | Example Supply |
| Invoice number | EX-E2E-100 | EX-E2E-100 |
| Date | 2026-03-14 | 2026-03-15 |
| Amount | USD 125.50 | USD 137.50 |

The first invoice includes ten units at USD 10, USD 100 subtotal, and USD 25.50 tax. The purchase-order and goods-receipt entries are provided manually by the reviewer; they are not retrieved from an ERP.

## What the actual browser and API run demonstrated

| Control | Observed outcome |
| --- | --- |
| Intake and review | Two different PDF documents were actually uploaded; the deterministic source-text extraction was displayed. |
| Potential duplicate | Same vendor and invoice number, despite different date and amount, produced a potential-match alert. |
| Evidence and correction | A reviewer saved six source-backed critical field corrections; revisions were tracked. |
| Missing PO/receipt evidence | Reconciliation returned `INSUFFICIENT_EVIDENCE`; an approver's attempted approval returned HTTP 409 with the matching constraint. |
| Matched reviewer inputs | Entered order and receipt quantities were consistent; the next reconciliation returned `FULL_MATCH`. |
| Unresolved duplicate | Even with a full reconciliation match, approval returned HTTP 409 (`duplicate_review_required`). |
| Duplicate decision and concurrent changes | An explicit reviewer disposition was saved; concurrent dispositions based on the same revision returned one HTTP 200 and one HTTP 409. |
| Stale approval and current approval | A stale approval returned 409. A separate authorized approver then explicitly approved the current revision; the interface reported the approved snapshot available for export. |
| New correction after approval | A new source-backed correction invalidated export eligibility until another approval. |
| Confirmed duplicate | The second invoice was marked `DUPLICATE_CONFIRMED`; no approved export was available. |
| Roles and tenant scope | The viewer lacked an approval button; the second tenant could not access the first tenant's run and the API returned 404. |
| Responsive UI | The acceptance journey included English desktop/tablet/mobile and Persian RTL mobile snapshots; layout assertions passed. |

The browser journey completed with exit code 0 on December 30, 2026, using Python 3.12.16, Node 24.24.0, Playwright 1.66.1, Chromium 158.0.8127.0 and deterministic extraction. The independently published [CI run #183](https://github.com/MahdiNavaei/Dibiran/actions/runs/52567161519) also passed the backend, frontend, performance smoke and real browser jobs.

## Reproduce the result

1. Check out the `v1.0.0-preview` tag and follow the release README's fresh local preview setup. Use isolated synthetic accounts and a unique JWT secret. Do not reuse any actual financial data or credentials.
2. Follow the [browser-e2e workflow](https://github.com/MahdiNavaei/Dibiran/blob/v1.0.0-preview/.github/workflows/ci.yml) for the four test roles, database, OCR languages, and ports; never expose these test accounts to an external network.
3. Build the production frontend, start the backend and frontend on loopback, install Chromium with Playwright, then run `npm run test:browser` in `frontend/`.
4. Read the assertions and the synthetic input construction in [frontend/tests/browser-e2e.cjs](https://github.com/MahdiNavaei/Dibiran/blob/v1.0.0-preview/frontend/tests/browser-e2e.cjs). A successful run ends with `Browser journey passed`.

## Why use Dibiran?

If you need to inspect financial-document decisions and their evidence in a local, human-reviewed workflow, this preview provides a working example rather than only a parsing function. It is not a replacement for an accounting system, ERP or payment authority. Exact financial reconciliation, duplicate disposition, and authorization are distinct controls.

**Limits:** the scenario is a controlled synthetic acceptance experiment, not a real customer incident or a measurement of fraud prevented, accuracy, money saved or production reliability. The match checks manually entered evidence, not actual supplier authenticity, ERP ingestion, payment or cumulative invoice matching. General invoice accuracy, scanned Persian OCR, live model inference and production deployment are unverified. A dismissed potential duplicate is a human decision, not a guarantee of legitimacy. Do not authorize real payments using this preview.

This maintainer case study was prepared with AI assistance; the described test execution and recorded UI were real.
