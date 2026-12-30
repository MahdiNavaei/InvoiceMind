<div align="center">

# Dibiran

### Intelligent Invoice Processing & Review

Dibiran (دبیران) takes its name from historic Iranian scribes. It is a bilingual workspace for invoice intake, evidence review, and accountable decisions. The default extraction path is deterministic and source-aware; configured local model inference is optional and has not been live-verified.

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111+-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)](https://nextjs.org)
[![TypeScript](https://img.shields.io/badge/TypeScript-Strict-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue?style=for-the-badge)](LICENSE)
[![Preview release](https://img.shields.io/badge/release-v1.0.0--preview-blue?style=for-the-badge)](https://github.com/MahdiNavaei/Dibiran/releases/tag/v1.0.0-preview)
</div>

---

**Release scope: v1.0 local preview.** This is a non-production candidate for testing evidence-first review with synthetic or non-sensitive local documents. The historical v0.3.0 tag is retained. **[Open the v1.0.0-preview release](https://github.com/MahdiNavaei/Dibiran/releases/tag/v1.0.0-preview)** for the current walkthrough, release notes, and artifacts. GitHub’s `latest` redirect points to the historical stable release, not this pre-release.

[![Watch the real Dibiran review walkthrough with a synthetic invoice](assets/readme/dibiran-preview-review.jpg)](https://github.com/MahdiNavaei/Dibiran/releases/download/v1.0.0-preview/Dibiran-v1.0-preview-demo-final.mp4)

**[Watch the 70-second real application walkthrough](https://github.com/MahdiNavaei/Dibiran/releases/download/v1.0.0-preview/Dibiran-v1.0-preview-demo-final.mp4)** · [Reproduce the invoice approval case](docs/case-study-invoice-approval.md) · [Recording provenance](https://github.com/MahdiNavaei/Dibiran/releases/download/v1.0.0-preview/walkthrough-provenance.json)

*Actual application screenshot (cropped to the review panel), synthetic data, CI #183. The default extractor did not invoke an LLM.*

## TL;DR for Reviewers

Dibiran provides a financial document workflow with:

- explicit quality gates instead of blind automation
- human-in-the-loop review and quarantine
- replayable lifecycle and audit logs
- tenant-scoped authentication, role-based review and explicit approved export
- potential duplicate checks and optional invoice / purchase order / goods receipt matching
- evaluation-aware and policy-driven decisioning

---

## Why Dibiran?

Invoice review needs traceable evidence, controlled decisions, and clear handling when source data is incomplete.

Dibiran is built to solve this operational gap:

- **Decision traceability**: why was a run routed for review or marked ready?
- **Controlled automation**: when must review or export be blocked?
- **Operational safety**: replay, quarantine, and explicit reason codes
- **Bilingual operations**: practical workflows for FA/EN teams

**Reproducible case study:** [When an invoice looks valid, but approval should still be blocked](docs/case-study-invoice-approval.md) — a real local browser/API acceptance experiment with synthetic invoices, reconciliation, duplicate handling, and explicit approval.

## The Problem Dibiran Solves

Invoice processing can fail when source values are missing or unclear. Dibiran keeps those gaps visible.

Common production failure patterns:

- untraceable approval decisions
- confidence-only routing without policy checks
- missing containment for low-quality inputs
- no replayability for post-incident analysis

Dibiran addresses these as first-class design requirements, not afterthoughts.

---

## Design Principles

- Local-first inference (privacy before scale)
- Evidence before confidence
- Policy-driven automation
- Replayable and auditable runs
- Safe defaults over aggressive automation

## What Dibiran Is NOT

- Not an OCR benchmark project
- Not a generic prompt demo
- Not an ERP replacement
- Not designed for blind fully automated posting

---

## Implementation Status

| Area | Status |
|---|---|
| Source-aware deterministic extraction and review gates | ✅ Implemented |
| Review UI and quarantine flow | ✅ Implemented |
| Audit trail and replay controls | ✅ Implemented |
| Quality gates and policy routing | ✅ Implemented |
| Evaluation and Gold Set workflow | 🧪 Sample implementation |
| Calibrated model confidence | ⏳ Not established |
| Capacity and change governance | 🟡 Baseline implemented, expansion planned |

Status legend:

- ✅ Implemented in current codebase
- 🧪 Implemented as sample/evaluation workflow
- 🟡 Implemented foundation with planned hardening

---

## Research-Informed Foundations

Dibiran design choices are aligned with current public guidance on trustworthy AI operations and secure LLM deployment:

- NIST AI RMF 1.0 (Govern, Map, Measure, Manage): https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-ai-rmf-10
- NIST AI RMF Generative AI Profile: https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence
- OWASP Top 10 for LLM Applications: https://owasp.org/www-project-top-10-for-large-language-model-applications/
- GitHub README guidance (structure, discoverability, relative assets): https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes

## Related Open Source Landscape

Dibiran takes inspiration from adjacent OSS ecosystems while focusing on financial-governance-safe workflows:

- docTR (OCR stack and document parsing patterns): https://github.com/mindee/doctr
- InvoiceNet / invoice2data (invoice extraction baselines): https://github.com/naiveHobo/InvoiceNet, https://github.com/invoice-x/invoice2data
- Langfuse (LLM observability mindset for production systems): https://github.com/langfuse/langfuse

---

## Visual Walkthrough

### 1) System Architecture

Core flow:

`Ingestion -> Validation -> Text/OCR source -> Deterministic extraction by default -> Review gate -> Explicit approval -> Export`

Architecture highlights:

- storage isolation (`raw`, `runs/artifacts`, `audit`, `quarantine`)
- local runtime with versioned config bundles
- governance endpoints for runtime/version/risk visibility

### 2) End-to-End Run Lifecycle

Primary states:

`RECEIVED -> VALIDATED -> EXTRACTED -> GATED -> (AUTO_APPROVED | NEEDS_REVIEW) -> FINALIZED`

Control points include cancel/replay and explicit escalation paths. Internal quality gate labels do not bypass the separate reviewer/approver decision and export gate.

### 3) Review Workbench

Review UX supports:

- queue-based triage
- field-level confidence and evidence context
- correction and comparison workflows
- manually supplied purchase order and receipt matching, with exact monetary evidence and fail-closed contradictions

![Actual synthetic purchase-order and receipt matching form, showing a full match](assets/readme/dibiran-preview-reconcile.jpg)

*Actual production-browser CI screenshot, cropped. Purchase-order and receipt inputs are reviewer-provided; the match is not ERP or payment verification.*

### 4) Quality Gates and Decisioning

Gate categories include:

- required fields
- critical field validation
- evidence coverage
- consistency checks
- risk thresholds

### 5) Quarantine and Data Quality

Quarantine is reason-code-driven and reprocessable, so failures are contained rather than silently accepted.

### 6) Evaluation and Gold Set

Evaluation outputs support field-level and document-level analysis, including tradeoffs between review pressure and critical error risk.

---

## Known Failure Modes (By Design)

Dibiran explicitly detects and contains high-risk failure classes such as:

- low-quality scans and weak OCR confidence
- missing required or critical fields
- unsupported currency or consistency violations
- schema-breaking or evidence-poor outputs

These cases are routed to quarantine or review, never silently auto-approved.

## Automation Philosophy

The extraction and quality gates assess whether:

- required fields are present and valid
- critical checks pass
- evidence coverage is sufficient
- consistency rules hold
- risk thresholds are not exceeded

Otherwise, the system defaults to human review. A successful extraction or an internal `AUTO_APPROVED` quality assessment is not financial approval. Export of the approved result requires an explicit current approval by an authorized user; required reconciliation or duplicate review must be resolved.

## Operational Guarantees

- Every decision is traceable to gate results and reason codes
- Runs can be replayed for investigation; this is not proof of deterministic equivalence of live model outputs
- Runtime configuration versions are recorded; a configured model version is not proof of model invocation
- Every failure path is explicit (review or quarantine)

---

## When to choose Dibiran

Document parsers, invoice extraction libraries, document archives and full ERP systems address different needs. Dibiran focuses on the review boundary after extraction: source evidence, duplicate dispositions, explicit current approval and controlled export.

[Read the selection guide: Dibiran, invoice2data, Docling, Paperless-ngx and Odoo](docs/why-dibiran.md). This is a documented-use comparison, not a competitor benchmark.

---

## Demo Scenario (5 Minutes)

1. Use a synthetic invoice fixture in an isolated local environment.
2. Observe validation outcome and quarantine reason code.
3. Reprocess after configuration adjustment.
4. Review extracted fields with evidence and gate outcomes.
5. Finalize and export with audit traceability.

---

## Tech Stack

### Backend

- Python 3.11+
- FastAPI
- SQLAlchemy + Alembic
- SQLite (default)

### Frontend

- Next.js 16 (App Router)
- React 19
- TypeScript (strict)

### Runtime and Config

- versioned runtime bundles in `config/`
- model registry in `models.yaml`
- local storage roots for raw, runs, quarantine, and audit artifacts

---

## Quick Start

### Prerequisites

- Python `3.11+`
- Node.js `22+`
- npm

### Fresh local preview setup

Use a fresh database and synthetic/non-sensitive documents. Do not expose this preview to an untrusted network. Create a new local admin and JWT signing secret; no default username/password is enabled. Keep credentials outside Git. Existing historical databases require a backed-up migration review; do not overwrite them.

**PowerShell (Windows, repository root):**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:INVOICEMIND_DB_URL = "sqlite:///./dibiran-preview.db"
$env:INVOICEMIND_STORAGE_ROOT = "./preview-storage"
$env:INVOICEMIND_JWT_SECRET = (.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))")
$pw = Read-Host "Choose a unique local demo password"
$env:INVOICEMIND_BOOTSTRAP_USERS_JSON = ConvertTo-Json -Compress -InputObject @(@{username="demo-admin"; password=$pw; tenant_id="demo"; roles=@("Admin")}) -Depth 4
.\.venv\Scripts\python.exe scripts\migrate.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Bash (Linux/macOS, repository root):**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export INVOICEMIND_DB_URL=sqlite:///./dibiran-preview.db
export INVOICEMIND_STORAGE_ROOT=./preview-storage
export INVOICEMIND_JWT_SECRET="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
read -rs -p "Choose a unique local demo password: " DIBIRAN_DEMO_PASSWORD; echo
export DIBIRAN_DEMO_PASSWORD
export INVOICEMIND_BOOTSTRAP_USERS_JSON="$(.venv/bin/python -c 'import os,json; print(json.dumps([{"username":"demo-admin","password":os.environ["DIBIRAN_DEMO_PASSWORD"],"tenant_id":"demo","roles":["Admin"]}]))')"
unset DIBIRAN_DEMO_PASSWORD
.venv/bin/python scripts/migrate.py
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open a **second terminal** in the repository:

```bash
cd frontend
npm ci
npm run build
npm start -- --hostname 127.0.0.1 --port 3000
```

Open `http://127.0.0.1:3000/en/login` (or `/fa/login`) and sign in as `demo-admin` using the password you chose. Check backend readiness at `http://127.0.0.1:8000/ready`. Tesseract and the desired language packs are optional system prerequisites for image OCR, not included in the repository. The Windows `run.bat` is a convenience launcher only, after dependencies and authentication environment are configured.

---

## Optional Local Model Configuration

The default provider is deterministic. Local text-model inference can be configured with Ollama or a loopback OpenAI-compatible endpoint; no live provider call was performed for this release work. Image VLM inference is not implemented.

1. Use the backend process environment. The `.env.example` file documents settings; the migration and startup examples use explicit environment variables.

2. If a local provider is available, set `INVOICEMIND_EXTRACTION_PROVIDER`, `INVOICEMIND_LOCAL_MODEL_BASE_URL`, and `INVOICEMIND_LOCAL_MODEL_NAME`. Keep the endpoint on loopback. Model version fields are configuration metadata and do not prove a model was invoked.

Runtime metadata environment names remain:

- `INVOICEMIND_MODEL_VERSION`
- `INVOICEMIND_MODEL_RUNTIME`
- `INVOICEMIND_MODEL_QUANTIZATION`
- `INVOICEMIND_PROMPT_VERSION`
- `INVOICEMIND_TEMPLATE_VERSION`
- `INVOICEMIND_ROUTING_VERSION`
- `INVOICEMIND_POLICY_VERSION`

3. Keep large model weights outside Git; store metadata in `models.yaml`.

4. Configure frontend API bridge:

```powershell
Copy-Item frontend/.env.local.example frontend/.env.local
```

Set `INVOICEMIND_API_BASE_URL` only if a different local backend is needed. Use the login form for authentication; do not store account credentials in the frontend configuration.

---

## API Surface (Main)

- `GET /health`
- `GET /ready`
- `GET /metrics`
- `POST /v1/auth/token`
- `POST /v1/documents`
- `GET /v1/documents/{document_id}`
- `POST /v1/documents/{document_id}/runs`
- `GET /v1/runs/{run_id}`
- `POST /v1/runs/{run_id}/cancel`
- `POST /v1/runs/{run_id}/replay`
- `GET /v1/runs/{run_id}/export`
- `GET /v1/quarantine`
- `GET /v1/quarantine/{item_id}`
- `POST /v1/quarantine/{item_id}/reprocess`
- `GET /v1/audit/verify`
- `GET /v1/audit/events`
- `GET /v1/governance/runtime-versions`
- `POST /v1/governance/change-risk`
- `POST /v1/governance/capacity-estimate`

---

## Quality and Test Commands

Backend:

```powershell
pytest
```

Frontend:

```powershell
cd frontend
npm run typecheck
npm run test
npm run build
```

---

## Architecture Decisions

The following decisions define current system direction:

- **ADR-001**: Local-first inference for financial documents
- **ADR-002**: Evidence-first extraction over confidence-only routing
- **ADR-003**: Policy-driven gates over implicit model thresholds

---

## Repository Layout

```text
Dibiran/
├─ app/                    # backend services, orchestration, API
├─ frontend/               # Next.js bilingual operations UI
├─ config/                 # versioned model/prompt/template/policy/routing bundles
├─ scripts/                # migration and utility scripts
├─ tests/                  # backend test suites
├─ tools/                  # performance and benchmark tools
├─ assets/readme/          # README visual assets
├─ Docs/README.md          # unified technical documentation
├─ run.bat                 # Windows one-click startup
├─ LICENSE                 # AGPL-3.0
└─ SECURITY.md             # vulnerability reporting policy
```

---

## Future Work

- stronger calibration with larger and more diverse Gold Sets
- tighter reviewer-feedback loop into evaluation cycles
- deeper multi-tenant isolation and governance hardening
- richer observability export and dashboarding

---

## License and Security

- License: `AGPL-3.0` (`LICENSE`)
- Security Policy: `SECURITY.md`

---

The local-preview checkpoint passed 102 backend tests, frontend typecheck/tests, security audit gates, performance smoke and real Chromium workflow with a synthetic invoice. Independent fresh-database migration, readiness, login and 102 backend tests also passed. See [CI #183](https://github.com/MahdiNavaei/Dibiran/actions/runs/52567161519). Live local model inference, Persian OCR quality, production deployment, general invoice accuracy, automated ERP verification and prior-invoice cumulative matching are not verified. Do not use this preview to authorize real payments.
