from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import orchestrator
from app.routers import runs
from app.schemas import ReviewRequest
from app.services.extraction import OCRResult
from app.orchestrator import StageExecutionError


def test_ocr_stage_fails_closed_without_source_text(monkeypatch):
    monkeypatch.setattr(
        orchestrator,
        "run_ocr",
        lambda *_args: OCRResult(
            text="",
            provider="unavailable",
            confidence=0.0,
            details={"reason": "no_ocr_engine_available"},
        ),
    )
    doc = SimpleNamespace(storage_path="/unused/invoice.pdf", filename="invoice.pdf")

    with pytest.raises(StageExecutionError) as exc:
        orchestrator._stage_ocr("run-1", doc, {})

    assert exc.value.error_code == "OCR_UNAVAILABLE"


def test_review_required_run_does_not_write_export_artifact(monkeypatch):
    def fail_if_saved(*_args, **_kwargs):
        raise AssertionError("review-required run must not write an export artifact")

    monkeypatch.setattr(orchestrator, "save_run_artifact", fail_if_saved)
    details = orchestrator._stage_export(
        "run-1",
        {
            "quality_status": "NEEDS_REVIEW",
            "quality_reasons": ["EVIDENCE_INSUFFICIENT"],
            "review_decision": "NEEDS_REVIEW",
        },
    )

    assert details == {"export_artifact": None, "skipped": "EXPLICIT_REVIEW_APPROVAL_REQUIRED"}


def test_export_api_rejects_review_required_run(monkeypatch):
    run = SimpleNamespace(
        id="run-1",
        tenant_id="tenant-1",
        status="NEEDS_REVIEW",
        review_decision="NEEDS_REVIEW",
        result_json='{"total": 108}',
    )
    monkeypatch.setattr(runs, "get_run", lambda *_args, **_kwargs: run)
    monkeypatch.setattr(runs, "_latest_review_revision", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        runs,
        "append_audit_event",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("rejected export must not be audited as exported")
        ),
    )

    with pytest.raises(HTTPException) as exc:
        runs.export_run_output(
            "run-1",
            db=object(),
            user={"tenant_id": "tenant-1", "username": "reviewer", "roles": ["Approver"]},
            accept_language=None,
        )

    assert exc.value.status_code == 409
    assert exc.value.detail == "Latest review revision must be explicitly approved before export"

def test_export_api_allows_an_approved_run(monkeypatch):
    run = SimpleNamespace(
        id="run-approved",
        tenant_id="tenant-1",
        status="SUCCESS",
        review_decision="APPROVED",
        result_json='{"total": 108}',
    )
    exported = []
    monkeypatch.setattr(runs, "get_run", lambda *_args, **_kwargs: run)
    monkeypatch.setattr(
        runs,
        "_latest_review_revision",
        lambda *_args, **_kwargs: SimpleNamespace(action="APPROVED", result_json='{"total": 108}'),
    )
    monkeypatch.setattr(runs, "append_audit_event", lambda *args, **kwargs: exported.append((args, kwargs)))
    monkeypatch.setattr(runs, "_duplicate_signal", lambda *_args, **_kwargs: {
        "status": "NO_MATCH",
        "candidate_count": 0,
        "analysis_fingerprint": "test-no-match",
        "candidates": [],
    })

    response = runs.export_run_output(
        "run-approved",
        db=object(),
        user={"tenant_id": "tenant-1", "username": "approver", "roles": ["Approver"]},
        accept_language=None,
    )

    assert response.status == "SUCCESS"
    assert response.review_decision == "APPROVED"
    assert response.result == {"total": 108}
    assert len(exported) == 1


def test_missing_identity_without_hash_cannot_bypass_approval_gate(monkeypatch):
    run = SimpleNamespace(
        id="run-incomplete",
        tenant_id="tenant-1",
        status="NEEDS_REVIEW",
        result_json='{"vendor_name":null,"invoice_no":null,"invoice_date":null,"total":null,"currency":null,"currency_unit":null,"field_evidence":{}}',
    )
    monkeypatch.setattr(runs, "get_run", lambda *_args, **_kwargs: run)
    monkeypatch.setattr(runs, "_latest_review_revision", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        runs,
        "_duplicate_signal",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("duplicate check must not bypass missing critical invoice evidence")
        ),
    )
    request = ReviewRequest(action="APPROVE", reason="Attempt incomplete approval", expected_revision=0)

    with pytest.raises(HTTPException) as exc:
        runs.review_run(
            "run-incomplete",
            payload=request,
            db=object(),
            user={"tenant_id": "tenant-1", "username": "approver", "roles": ["Approver"]},
        )

    assert exc.value.status_code == 409
    assert exc.value.detail["error"] == "invoice_not_approvable"
    assert "vendor_name" in exc.value.detail["fields"]
    assert "invoice_no" in exc.value.detail["fields"]


def test_reconciliation_action_rejects_viewer_and_cross_tenant_run(monkeypatch):
    request = ReviewRequest(action="RECONCILE", reason="Check provided records", expected_revision=0, reconciliation={})
    monkeypatch.setattr(runs, "get_run", lambda *_a, **_k: None)
    with pytest.raises(HTTPException) as exc:
        runs.review_run("private-run", payload=request, db=object(), user={"tenant_id":"other","username":"reviewer","roles":["Reviewer"]})
    assert exc.value.status_code == 404

    run = SimpleNamespace(id="run-1",tenant_id="tenant-a",status="SUCCESS",result_json='{"line_items":[]}')
    monkeypatch.setattr(runs,"get_run",lambda *_a,**_k:run)
    with pytest.raises(HTTPException) as exc:
        runs.review_run("run-1",payload=request,db=object(),user={"tenant_id":"tenant-a","username":"viewer","roles":["Viewer"]})
    assert exc.value.status_code == 403


def test_reconciliation_review_uses_revision_conflict_guard(monkeypatch):
    run=SimpleNamespace(id="run-1",tenant_id="tenant-a",status="SUCCESS",result_json='{"line_items":[]}')
    monkeypatch.setattr(runs,"get_run",lambda *_a,**_k:run)
    monkeypatch.setattr(runs,"_latest_review_revision",lambda *_a,**_k:SimpleNamespace(revision_number=2,result_json=run.result_json))
    request=ReviewRequest(action="RECONCILE",reason="Check provided records",expected_revision=1,reconciliation={})
    with pytest.raises(HTTPException) as exc:
        runs.review_run("run-1",payload=request,db=object(),user={"tenant_id":"tenant-a","username":"reviewer","roles":["Reviewer"]})
    assert exc.value.status_code == 409
