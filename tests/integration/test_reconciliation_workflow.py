import json

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import Document, ReviewRevision, Run
from app.routers import runs as run_routes
from app.schemas import ReviewRequest


def test_persisted_reconciliation_required_match_approval_and_export(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = session_factory()
    try:
        document = Document(id="doc-reconcile", tenant_id="tenant-a", filename="synthetic.pdf", content_type="application/pdf",
                            size_bytes=1, storage_path="synthetic.pdf")
        invoice = {
            "vendor_name": "Example Vendor", "invoice_no": "INV-10", "invoice_date": "2026-01-10",
            "subtotal": "20", "tax": "0", "discount": "0", "total": "20", "currency": "USD", "currency_unit": "USD",
            "line_items": [{"description":"Widget A","quantity":"2","unit_price":"10.00","amount":"20.00"}],
            "field_evidence": {
                "vendor_name":[{"snippet":"Vendor: Example Vendor"}],
                "invoice_no":[{"snippet":"Invoice No: INV-10"}],
                "invoice_date":[{"snippet":"Invoice Date: 2026-01-10"}],
                "subtotal":[{"snippet":"Subtotal: 20.00 USD"}],
                "tax":[{"snippet":"Tax: 0.00 USD"}],
                "discount":[{"snippet":"Discount: 0.00 USD"}],
                "total":[{"snippet":"Total: 20.00 USD"}],
                "currency":[{"snippet":"Total: 20.00 USD"}],
                "currency_unit":[{"snippet":"Total: 20.00 USD"}],
                "line_items.0.description":[{"snippet":"Widget A"}],
                "line_items.0.quantity":[{"snippet":"Quantity: 2"}],
                "line_items.0.unit_price":[{"snippet":"Unit Price: 10.00"}],
                "line_items.0.amount":[{"snippet":"Line Total: 20.00"}],
            },
        }
        run = Run(id="run-reconcile", document_id=document.id, tenant_id="tenant-a", status="SUCCESS",
                  result_json=json.dumps(invoice), validation_issues_json="[]")
        db.add_all([document, run])
        db.commit()
        audit = []
        monkeypatch.setattr(run_routes, "append_audit_event", lambda *args, **kwargs: audit.append((args, kwargs)))
        monkeypatch.setattr(run_routes, "_duplicate_signal", lambda *_a, **_k: {
            "status":"NO_MATCH", "candidate_count":0, "analysis_fingerprint":"none", "candidates":[]
        })
        reviewer = {"tenant_id":"tenant-a","username":"reviewer","roles":["Reviewer"]}
        approver = {"tenant_id":"tenant-a","username":"approver","roles":["Approver"]}

        missing = run_routes.review_run(
            run.id,
            ReviewRequest(action="RECONCILE",reason="Matching is required",expected_revision=0,reconciliation={}),
            db=db,user=reviewer,
        )
        assert missing.action == "RECONCILED"
        assert missing.result["_reconciliation"]["status"] == "INSUFFICIENT_EVIDENCE"
        latest = db.query(ReviewRevision).filter_by(run_id=run.id).one()
        assert json.loads(latest.result_json)["_reconciliation"]["required"] is True

        with __import__("pytest").raises(HTTPException) as blocked:
            run_routes.review_run(
                run.id, ReviewRequest(action="APPROVE",reason="Try missing evidence",expected_revision=1),
                db=db,user=approver,
            )
        assert blocked.value.status_code == 409
        assert "purchase_order_goods_receipt_not_fully_matched" in blocked.value.detail["fields"]

        good_input = {
            "purchase_order": {
                "reference":"PO-10","currency":"USD","currency_unit":"USD",
                "lines":[{"line_number":1,"description":"Widget A","quantity":"5","unit_price":"10.00","amount":"50.00"}],
            },
            "goods_receipt": {
                "reference":"GR-10","purchase_order_reference":"PO-10",
                "lines":[{"purchase_order_line_number":1,"received_quantity":"2"}],
            },
        }
        reconciled = run_routes.review_run(
            run.id,
            ReviewRequest(action="RECONCILE",reason="Compared synthetic records",expected_revision=1,reconciliation=good_input),
            db=db,user=reviewer,
        )
        assert reconciled.revision == 2
        assert reconciled.result["_reconciliation"]["status"] == "FULL_MATCH"
        latest = db.query(ReviewRevision).filter_by(run_id=run.id).order_by(ReviewRevision.revision_number.desc()).first()
        assert json.loads(latest.result_json)["_reconciliation"]["records"]["purchase_order"]["reference"] == "PO-10"

        approved = run_routes.review_run(
            run.id, ReviewRequest(action="APPROVE",reason="Reviewed full three-way match",expected_revision=2),
            db=db,user=approver,
        )
        assert approved.action == "APPROVED"
        exported = run_routes.export_run_output(run.id, db=db, user=approver, accept_language=None)
        assert exported.review_decision == "APPROVED"
        assert exported.result["_reconciliation"]["status"] == "FULL_MATCH"
        assert any(call[0][0] == "run_reviewed" for call in audit)
    finally:
        db.close()
        Base.metadata.drop_all(engine)
        engine.dispose()
