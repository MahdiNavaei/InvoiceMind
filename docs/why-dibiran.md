# Why Dibiran? Choose the right tool for invoice review

Dibiran starts from a practical question: **what has to be true before extracted invoice data should become an approved export?**

The current [v1.0.0 local preview](https://github.com/MahdiNavaei/Dibiran/releases/tag/v1.0.0-preview) is an AGPL-3.0, bilingual (English/Persian) review workbench. It supports a source-aware default extraction path, review and correction, potential-duplicate checks, manually entered purchase-order and goods-receipt reconciliation, explicit human approval, and a revision-aware export gate.

[Watch the real browser demo (70 seconds)](https://github.com/MahdiNavaei/Dibiran/releases/download/v1.0.0-preview/Dibiran-v1.0-preview-demo-final.mp4) · [Reproduce the acceptance experiment](case-study-invoice-approval.md).

## Which tool fits which problem?

The tools below solve important but partly different problems. The comparison describes documented capabilities and intended use, **not an execution benchmark, a claim of superiority, or an exhaustive feature matrix**. No competing software was run in this experiment.

| Project or category | What its official documentation emphasizes | When I would choose it |
| --- | --- | --- |
| [invoice2data](https://invoice2data.readthedocs.io/stable/usage.html) | Invoice field extraction via document readers and templates; structured output and a Python API. | Integrating invoice extraction into a custom accounting pipeline. |
| [Docling](https://docling-project.github.io/docling/) | Document conversion, layout and structured content, information extraction, OCR and APIs. | Converting complex documents for downstream data or AI tasks. |
| [Paperless-ngx](https://docs.paperless-ngx.com/) | Searchable document archive, OCR, tagging, workflows, permissions and document intelligence. | Organizing, finding, and managing documents across a personal or organizational archive. |
| [Odoo Purchase/Accounting](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/purchase/manage_deals/manage.html) | Integrated purchase/vendor bill lifecycle and matching against receipts. | An operational ERP/accounting workflow with authoritative purchase, receipt and payment records. |
| **Dibiran** | Local, bounded invoice review with explicit evidence, revision and export rules demonstrated against synthetic documents. | Evaluating a standalone human-review and control workflow before considering an accounting integration. |

For a real enterprise deployment, these roles may be complementary. Dibiran does not currently implement an integration with the tools above, automatic ERP verification, or financial payment execution.

## What we have demonstrated

The local preview was run twice with a fresh SQLite database, real FastAPI backend and production Next.js build in Chromium. A synthetic invoice and its variant generated a duplicate alert; missing reconciliation evidence prevented approval. Entered purchase and receipt data matched; the potential duplicate still had to be reviewed. A separate approver authorized the current revision, then a later correction made export unavailable again. The test also asserted stale/concurrent revision conflicts and tenant isolation. Read the [exact acceptance case](case-study-invoice-approval.md) for reproduction and limitations.

The useful distinction is not "AI versus no AI." It is preserving the decision and evidence trail after extraction.

## Where the preview is appropriate

- For engineers evaluating document-intelligence and human-in-the-loop architectures with synthetic or non-sensitive local examples.
- For finance-automation specialists exploring an explicit review boundary and failure states.
- For contributors who want to improve multilingual document review, datasets, or measurable evaluation.

For now, use a fresh database and local loopback services as described in the README. Do not expose the preview to an untrusted network, ingest customer financial records, or authorize real payments through it.

## What is next

Representative multilingual document evaluation, independently verified live provider inference, install/deployment hardening, and carefully scoped integration with actual accounting systems are next-stage work, not claims about the released preview.

This maintainer guide was prepared with AI assistance and refers to primary project documentation and the real bounded Dibiran acceptance experiment.
