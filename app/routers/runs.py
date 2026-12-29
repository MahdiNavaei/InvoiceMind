from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy.exc import IntegrityError

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.audit import append_audit_event
from app.config import settings
from app.database import get_db
from app.i18n import pick_lang, t
from app.metrics import metrics
from app.models import DocumentFingerprint, ReviewRevision, Run
from app.orchestrator import process_run
from app.repositories import (
    count_runs_by_status,
    create_run,
    get_document,
    get_latest_open_quarantine_for_document,
    get_run,
    get_run_by_idempotency,
    list_run_stages,
    update_run_status,
)
from app.schemas import (
    CancelResponse,
    ReviewRequest,
    ReviewRevisionOut,
    RunCreateResponse,
    RunExportResponse,
    RunOut,
    RunStageOut,
)
from app.security import require_roles
from app.services.duplicates import build_duplicate_signal
from app.services.reconciliation import mark_reconciliation_stale, reconcile_invoice, reconciliation_blockers
from app.services.storage import load_run_artifact

router = APIRouter(prefix="/v1", tags=["runs"])

DUPLICATE_SCAN_WINDOW = 500


def _duplicate_signals(db: Session, targets: list[Run], *, tenant_id: str) -> dict[str, dict]:
    pool_query = (
        db.query(Run)
        .filter(Run.tenant_id == tenant_id, Run.result_json.isnot(None))
        .order_by(Run.created_at.desc(), Run.id.desc())
    )
    comparison_limited = pool_query.count() > DUPLICATE_SCAN_WINDOW
    pool = pool_query.limit(DUPLICATE_SCAN_WINDOW).all()
    records_by_id = {row.id: row for row in pool}
    for target in targets:
        records_by_id.setdefault(target.id, target)
    document_ids = sorted({row.document_id for row in records_by_id.values()})
    fingerprint_rows = (
        db.query(DocumentFingerprint)
        .filter(
            DocumentFingerprint.tenant_id == tenant_id,
            DocumentFingerprint.document_id.in_(document_ids or [""]),
        )
        .all()
    )
    hashes = {row.document_id: row.sha256 for row in fingerprint_rows}
    records: list[dict] = []
    for row in records_by_id.values():
        try:
            result = json.loads(row.result_json) if row.result_json else {}
        except (TypeError, json.JSONDecodeError):
            result = {}
        records.append({
            "run_id": row.id,
            "document_id": row.document_id,
            "result": result,
            "content_sha256": hashes.get(row.document_id),
        })
    records.sort(key=lambda item: item["run_id"])
    by_id = {item["run_id"]: item for item in records}
    return {
        target.id: build_duplicate_signal(
            by_id[target.id],
            records,
            comparison_limited=comparison_limited,
        )
        for target in targets
    }


def _duplicate_signal(db: Session, run: Run) -> dict:
    return _duplicate_signals(db, [run], tenant_id=run.tenant_id)[run.id]


def _duplicate_disposition(result: dict) -> dict | None:
    value = result.get("_duplicate_review")
    return value if isinstance(value, dict) else None


def _duplicate_disposition_matches(result: dict, signal: dict) -> bool:
    disposition = _duplicate_disposition(result)
    return bool(
        disposition
        and disposition.get("action") == "DISMISSED"
        and disposition.get("analysis_fingerprint") == signal.get("analysis_fingerprint")
    )


def _duplicate_review_required(signal: dict) -> bool:
    return signal.get("status") in {"POTENTIAL_MATCH", "COMPARISON_LIMITED"}


@router.post("/documents/{document_id}/runs", response_model=RunCreateResponse)
def create_document_run(
    document_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    accept_language: str | None = Header(default=None),
):
    lang = pick_lang(accept_language)
    tenant_id = user["tenant_id"]
    doc = get_document(db, document_id, tenant_id=tenant_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=t("doc_not_found", lang))

    if doc.ingestion_status != "ACCEPTED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=t("doc_quarantined", lang))
    if get_latest_open_quarantine_for_document(db, document_id=document_id, tenant_id=tenant_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=t("doc_quarantined", lang))

    if idempotency_key:
        existing = get_run_by_idempotency(db, idempotency_key, tenant_id=tenant_id)
        if existing:
            metrics.set_queue_depth(count_runs_by_status(db, "QUEUED"))
            return RunCreateResponse(run_id=existing.id, status=existing.status, message=t("run_created", lang))

    queued_depth = count_runs_by_status(db, "QUEUED", tenant_id=tenant_id)
    if queued_depth >= settings.queue_reject_depth:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=t("queue_overloaded", lang))

    run = create_run(
        db,
        document_id=document_id,
        tenant_id=tenant_id,
        requested_by=user["username"],
        idempotency_key=idempotency_key,
    )
    append_audit_event(
        "run_created",
        run_id=run.id,
        payload={
            "tenant_id": tenant_id,
            "document_id": document_id,
            "requested_by": user["username"],
            "idempotency_key": idempotency_key,
        },
    )
    metrics.inc("run_created")
    metrics.set_queue_depth(count_runs_by_status(db, "QUEUED"))
    if settings.execution_mode in {"background", "hybrid"}:
        background_tasks.add_task(process_run, run.id, "api-background")

    message = t("queue_backpressure", lang) if queued_depth >= settings.queue_warn_depth else t("run_created", lang)
    return RunCreateResponse(run_id=run.id, status=run.status, message=message)


@router.get("/runs")
def list_runs(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver", "Viewer", "Auditor")),
):
    query = db.query(Run).filter(Run.tenant_id == user["tenant_id"])
    total = query.count()
    rows = query.order_by(Run.created_at.desc(), Run.id.desc()).limit(limit).all()
    signals = _duplicate_signals(db, rows, tenant_id=user["tenant_id"])
    return {
        "items": [
            {
                "run_id": row.id,
                "document_id": row.document_id,
                "status": row.status,
                "review_decision": row.review_decision,
                "error_code": row.error_code,
                "created_at": row.created_at,
                "duplicate_status": signals[row.id]["status"],
                "duplicate_candidate_count": signals[row.id]["candidate_count"],
            }
            for row in rows
        ],
        "total": total,
    }


@router.get("/runs/{run_id}/duplicates")
def read_run_duplicates(
    run_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver", "Viewer", "Auditor")),
):
    run = get_run(db, run_id, tenant_id=user["tenant_id"])
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return {"run_id": run.id, **_duplicate_signal(db, run)}


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run_details(
    run_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver", "Viewer", "Auditor")),
    accept_language: str | None = Header(default=None),
):
    lang = pick_lang(accept_language)
    run = get_run(db, run_id, tenant_id=user["tenant_id"])
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=t("run_not_found", lang))

    stages = [
        RunStageOut(
            stage_name=s.stage_name,
            status=s.status,
            attempt=s.attempt,
            error_code=s.error_code,
            started_at=s.started_at,
            finished_at=s.finished_at,
        )
        for s in list_run_stages(db, run.id)
    ]

    review_reason_codes = json.loads(run.review_reason_codes_json) if run.review_reason_codes_json else None
    decision_log = json.loads(run.decision_log_json) if run.decision_log_json else None

    return RunOut(
        run_id=run.id,
        document_id=run.document_id,
        tenant_id=run.tenant_id,
        status=run.status,
        model_name=run.model_name,
        route_name=run.route_name,
        error_code=run.error_code,
        review_decision=run.review_decision,
        review_reason_codes=review_reason_codes,
        decision_log=decision_log,
        cancel_requested=run.cancel_requested,
        created_at=run.created_at,
        updated_at=run.updated_at,
        finished_at=run.finished_at,
        result=json.loads(run.result_json) if run.result_json else None,
        validation_issues=json.loads(run.validation_issues_json) if run.validation_issues_json else None,
        stages=stages,
    )


@router.post("/runs/{run_id}/cancel", response_model=CancelResponse)
def cancel_run(
    run_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver")),
    accept_language: str | None = Header(default=None),
):
    lang = pick_lang(accept_language)
    run = get_run(db, run_id, tenant_id=user["tenant_id"])
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=t("run_not_found", lang))
    run.cancel_requested = True
    if run.status == "QUEUED":
        update_run_status(db, run, status="CANCELLED", finished=True)
        metrics.inc("run_cancelled")
        append_audit_event("run_cancelled", run_id=run.id, payload={"cancelled_before_start": True, "tenant_id": run.tenant_id})
        metrics.set_queue_depth(count_runs_by_status(db, "QUEUED"))
    else:
        db.commit()
        db.refresh(run)
        append_audit_event("run_cancel_requested", run_id=run.id, payload={"status": run.status, "tenant_id": run.tenant_id})
    return CancelResponse(run_id=run.id, status=run.status, message=t("run_cancelled", lang))


@router.post("/runs/{run_id}/replay", response_model=RunCreateResponse)
def replay_run(
    run_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver")),
    accept_language: str | None = Header(default=None),
):
    lang = pick_lang(accept_language)
    old = get_run(db, run_id, tenant_id=user["tenant_id"])
    if not old:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=t("run_not_found", lang))

    queued_depth = count_runs_by_status(db, "QUEUED", tenant_id=user["tenant_id"])
    if queued_depth >= settings.queue_reject_depth:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=t("queue_overloaded", lang))

    run = create_run(
        db,
        document_id=old.document_id,
        tenant_id=old.tenant_id,
        requested_by=user["username"],
        replay_of_run_id=old.id,
    )
    append_audit_event(
        "run_replayed",
        run_id=run.id,
        payload={"replay_of_run_id": old.id, "requested_by": user["username"], "tenant_id": old.tenant_id},
    )
    metrics.inc("run_created")
    metrics.set_queue_depth(count_runs_by_status(db, "QUEUED"))
    if settings.execution_mode in {"background", "hybrid"}:
        background_tasks.add_task(process_run, run.id, "api-background")

    message = t("queue_backpressure", lang) if queued_depth >= settings.queue_warn_depth else t("run_created", lang)
    return RunCreateResponse(run_id=run.id, status=run.status, message=message)



def _latest_review_revision(db: Session, *, run_id: str, tenant_id: str) -> ReviewRevision | None:
    return (
        db.query(ReviewRevision)
        .filter(ReviewRevision.run_id == run_id, ReviewRevision.tenant_id == tenant_id)
        .order_by(ReviewRevision.revision_number.desc())
        .first()
    )


def _revision_result(db: Session, revision: ReviewRevision | None, run) -> dict:
    if revision:
        return json.loads(revision.result_json)
    return json.loads(run.result_json or "{}")


def _source_pages_for_run(run_id: str) -> list[dict]:
    payload = load_run_artifact(run_id, "ocr_meta.json")
    if not payload:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source evidence is unavailable")
    try:
        metadata = json.loads(payload.decode("utf-8"))
        pages = metadata["details"]["pages"]
    except (UnicodeDecodeError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source evidence is invalid") from exc
    if not isinstance(pages, list):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source evidence is invalid")
    return pages


def _normalise_digits(value: str) -> str:
    return value.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))


def _labelled_value(quote: str, labels: str) -> str | None:
    for line in quote.splitlines():
        match = re.match(rf"^\s*(?:{labels})\s*[:：#-]\s*(.*?)\s*$", line, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return None


def _decimal_tokens(value: str) -> list[Decimal]:
    normalized = _normalise_digits(value)
    tokens: list[Decimal] = []
    for token in re.findall(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?(?![\w.])", normalized):
        try:
            parsed = Decimal(token.replace(",", ""))
        except InvalidOperation:
            continue
        if parsed.is_finite():
            tokens.append(parsed)
    return tokens


def _correction_supported(field_name: str, value: str, quote: str) -> bool:
    normalized_quote = _normalise_digits(quote).strip()
    expected = _normalise_digits(value).strip()
    if not expected or not normalized_quote:
        return False

    text_labels = {
        "vendor_name": r"vendor|supplier|seller|فروشنده|صادرکننده|صادر کننده",
        "buyer_name": r"buyer|customer|bill\s+to|خریدار|مشتری",
        "invoice_no": r"invoice\s*(?:number|no\.?|#)|invoice\s*شماره|شماره\s*(?:فاکتور|صورتحساب)",
        "invoice_date": r"invoice\s*date|date|تاریخ\s*(?:فاکتور|صورتحساب)?",
    }
    if field_name in text_labels:
        labelled = _labelled_value(normalized_quote, text_labels[field_name])
        return labelled is not None and labelled.casefold() == expected.casefold()

    if field_name == "invoice_date_calendar":
        date_value = _labelled_value(normalized_quote, text_labels["invoice_date"])
        if date_value is None:
            return False
        if expected.casefold() == "jalali":
            return bool(re.search(r"(?<!\d)1[34]\d{2}[/-]\d{1,2}[/-]\d{1,2}(?!\d)", date_value))
        if expected.casefold() == "gregorian":
            return bool(re.search(r"(?<!\d)(?:19|20)\d{2}[/-]\d{1,2}[/-]\d{1,2}(?!\d)", date_value))
        return False

    money_labels = {
        "subtotal": r"subtotal|sub-total|جمع\s*جزء",
        "tax": r"tax|vat|مالیات",
        "discount": r"discount|تخفیف",
        "total": r"grand\s*total|total\s*(?:due|amount)?|amount\s*due|مبلغ\s*(?:کل|نهایی)|جمع\s*(?:کل|نهایی)",
    }
    if field_name in money_labels:
        labelled = _labelled_value(normalized_quote, money_labels[field_name])
        if labelled is None:
            return False
        expected_tokens = _decimal_tokens(expected)
        return len(expected_tokens) == 1 and expected_tokens[0] in _decimal_tokens(labelled)

    if field_name in {"currency", "currency_unit"}:
        labelled = _labelled_value(
            normalized_quote,
            r"currency|currency\s*unit|amount|total|grand\s*total|amount\s*due|مبلغ(?:\s+(?:کل|نهایی))?|جمع(?:\s+(?:کل|نهایی))?|واحد\s*پول|ارز",
        )
        if labelled is None:
            return False
        token = expected.casefold()
        aliases = {
            "usd": r"(?<![a-z])(?:usd|us\s*dollars?)(?![a-z])|\$",
            "eur": r"(?<![a-z])(?:eur|euros?)(?![a-z])|€",
            "gbp": r"(?<![a-z])(?:gbp|pounds?)(?![a-z])|£",
            "irr": r"(?<![a-z])irr(?![a-z])|ریال|\brials?\b",
            "rial": r"(?<![a-z])irr(?![a-z])|ریال|\brials?\b",
            "toman": r"تومان|\btomans?\b",
            "tomans": r"تومان|\btomans?\b",
        }
        if token in aliases:
            return bool(re.search(aliases[token], labelled, re.IGNORECASE))
        return False

    return False


def _approval_blockers(result: dict) -> list[str]:
    blockers: list[str] = []
    evidence = result.get("field_evidence")
    if not isinstance(evidence, dict):
        return ["field_evidence"]

    critical = ("vendor_name", "invoice_no", "invoice_date", "total", "currency", "currency_unit")
    for field_name in critical:
        value = result.get(field_name)
        if value is None or not str(value).strip():
            blockers.append(field_name)
            continue
        entries = evidence.get(field_name)
        valid = False
        if isinstance(entries, list):
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                quote = entry.get("snippet", entry.get("quote"))
                if isinstance(quote, str) and _correction_supported(field_name, str(value), quote):
                    valid = True
                    break
        if not valid:
            blockers.append(f"{field_name}_evidence")

    money = {}
    for field_name in ("subtotal", "tax", "discount", "total"):
        value = result.get(field_name)
        if value is None:
            continue
        try:
            money[field_name] = Decimal(str(value))
        except InvalidOperation:
            blockers.append(f"{field_name}_invalid")
    if all(name in money for name in ("subtotal", "tax", "discount", "total")):
        if money["subtotal"] + money["tax"] - money["discount"] != money["total"]:
            blockers.append("amount_arithmetic_mismatch")
    return blockers

def _apply_review_corrections(result: dict, corrections, pages: list[dict]) -> dict:
    updated = json.loads(json.dumps(result, ensure_ascii=False))
    evidence = updated.setdefault("field_evidence", {})
    page_map = {int(page.get("page", index + 1)): str(page.get("text") or "") for index, page in enumerate(pages)}
    money_fields = {"subtotal", "tax", "discount", "total"}
    allowed_fields = {
        "vendor_name", "buyer_name", "invoice_no", "invoice_date", "invoice_date_calendar",
        "subtotal", "tax", "discount", "total", "currency", "currency_unit",
    }
    for field_name, correction in corrections.items():
        if field_name not in allowed_fields:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Unsupported correction field: {field_name}")
        source_text = page_map.get(correction.page)
        if source_text is None or correction.end <= correction.start or source_text[correction.start:correction.end] != correction.quote:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Evidence span is invalid for {field_name}")
        value = correction.value
        if value is not None:
            value = value.strip()
            if not value:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Correction value is empty: {field_name}")
            if field_name in money_fields:
                try:
                    number = Decimal(value.replace(",", ""))
                except InvalidOperation as exc:
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Invalid decimal: {field_name}") from exc
                if not number.is_finite():
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Invalid decimal: {field_name}")
                value = format(number, "f").rstrip("0").rstrip(".") if "." in format(number, "f") else format(number, "f")
            if not _correction_supported(field_name, value, correction.quote):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Evidence does not support {field_name}")
        updated[field_name] = value
        evidence[field_name] = [{
            "page": correction.page,
            "snippet": correction.quote,
            "region": {"kind": "text_span", "start": correction.start, "end": correction.end},
        }]
    return updated


@router.get("/runs/{run_id}/source")
def read_run_source(
    run_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver", "Viewer", "Auditor")),
):
    run = get_run(db, run_id, tenant_id=user["tenant_id"])
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return {"run_id": run.id, "pages": _source_pages_for_run(run_id)}


@router.get("/runs/{run_id}/review", response_model=list[ReviewRevisionOut])
def list_review_revisions(
    run_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver", "Auditor")),
):
    run = get_run(db, run_id, tenant_id=user["tenant_id"])
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    revisions = (
        db.query(ReviewRevision)
        .filter(ReviewRevision.run_id == run_id, ReviewRevision.tenant_id == user["tenant_id"])
        .order_by(ReviewRevision.revision_number.asc())
        .all()
    )
    return [
        ReviewRevisionOut(
            revision=row.revision_number,
            action=row.action,
            actor=row.actor,
            reason=row.reason,
            result=json.loads(row.result_json),
            created_at=row.created_at,
        )
        for row in revisions
    ]


@router.post("/runs/{run_id}/review", response_model=ReviewRevisionOut)
def review_run(
    run_id: str,
    payload: ReviewRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Reviewer", "Approver")),
):
    run = get_run(db, run_id, tenant_id=user["tenant_id"])
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.status not in {"SUCCESS", "WARN", "NEEDS_REVIEW", "REJECTED"} or not run.result_json:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Run has no reviewable result")

    action = payload.action.strip().upper()
    if action not in {"CORRECT", "APPROVE", "REJECT", "DUPLICATE_DISMISS", "DUPLICATE_CONFIRM", "RECONCILE"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unsupported review action")
    roles = set(user["roles"])
    if action == "CORRECT" and not roles.intersection({"Admin", "Reviewer"}):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Reviewer role required")
    if action == "APPROVE" and not roles.intersection({"Admin", "Approver"}):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Approver role required")
    if action == "REJECT" and not roles.intersection({"Admin", "Reviewer", "Approver"}):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Reviewer or approver role required")
    if action in {"DUPLICATE_DISMISS", "DUPLICATE_CONFIRM", "RECONCILE"} and not roles.intersection({"Admin", "Reviewer"}):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Reviewer role required")
    if action == "CORRECT" and not payload.corrections:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Corrections are required")
    if action != "CORRECT" and payload.corrections:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="This action cannot include corrections")
    if action == "RECONCILE" and payload.reconciliation is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Reconciliation input is required")
    if action != "RECONCILE" and payload.reconciliation is not None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Reconciliation input is only valid for RECONCILE")
    if len(payload.corrections) > 50:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Too many corrected fields")

    latest = _latest_review_revision(db, run_id=run_id, tenant_id=user["tenant_id"])
    current_revision = latest.revision_number if latest else 0
    if payload.expected_revision != current_revision:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"expected_revision": payload.expected_revision, "current_revision": current_revision})
    result = _revision_result(db, latest, run)
    if action == "CORRECT":
        result = _apply_review_corrections(result, payload.corrections, _source_pages_for_run(run_id))
        result = mark_reconciliation_stale(result)
        stored_action = "CORRECTED"
    elif action == "RECONCILE":
        result["_reconciliation"] = reconcile_invoice(result, payload.reconciliation.purchase_order, payload.reconciliation.goods_receipt)
        stored_action = "RECONCILED"
    elif action in {"DUPLICATE_DISMISS", "DUPLICATE_CONFIRM"}:
        signal = _duplicate_signal(db, run)
        if not _duplicate_review_required(signal):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": "duplicate_review_not_needed", "status": signal["status"]},
            )
        disposition = "DISMISSED" if action == "DUPLICATE_DISMISS" else "CONFIRMED"
        result["_duplicate_review"] = {
            "action": disposition,
            "analysis_fingerprint": signal["analysis_fingerprint"],
            "candidate_run_ids": [candidate["run_id"] for candidate in signal["candidates"]],
            "reason": payload.reason.strip(),
            "actor": user["username"],
        }
        stored_action = "DUPLICATE_DISMISSED" if disposition == "DISMISSED" else "DUPLICATE_CONFIRMED"
    elif action == "APPROVE":
        blockers = _approval_blockers(result) + reconciliation_blockers(result)
        if blockers:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": "invoice_not_approvable", "fields": blockers},
            )
        signal = _duplicate_signal(db, run)
        if _duplicate_review_required(signal) and not _duplicate_disposition_matches(result, signal):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": "duplicate_review_required", "duplicate_status": signal["status"]},
            )
        stored_action = "APPROVED"
    else:
        stored_action = "REJECTED"

    revision = ReviewRevision(
        run_id=run.id,
        tenant_id=run.tenant_id,
        revision_number=current_revision + 1,
        action=stored_action,
        actor=user["username"],
        reason=payload.reason.strip(),
        result_json=json.dumps(result, ensure_ascii=False),
    )
    db.add(revision)
    try:
        if stored_action == "CORRECTED":
            run.result_json = json.dumps(result, ensure_ascii=False)
            run.review_decision = "NEEDS_REVIEW"
            run.status = "NEEDS_REVIEW"
        elif stored_action == "APPROVED":
            run.result_json = json.dumps(result, ensure_ascii=False)
            run.review_decision = "APPROVED"
            run.status = "WARN" if run.validation_issues_json and json.loads(run.validation_issues_json) else "SUCCESS"
        elif stored_action == "RECONCILED":
            run.result_json = json.dumps(result, ensure_ascii=False)
            run.review_decision = "RECONCILIATION_RECORDED"
            run.status = "NEEDS_REVIEW"
        elif stored_action in {"DUPLICATE_DISMISSED", "DUPLICATE_CONFIRMED"}:
            run.result_json = json.dumps(result, ensure_ascii=False)
            run.review_decision = "DUPLICATE_REVIEWED" if stored_action == "DUPLICATE_DISMISSED" else "DUPLICATE_CONFIRMED"
            run.status = "NEEDS_REVIEW"
        else:
            run.result_json = json.dumps(result, ensure_ascii=False)
            run.review_decision = "REJECTED"
            run.status = "REJECTED"
        run.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(revision)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Review revision changed concurrently") from exc

    append_audit_event(
        "run_reviewed",
        run_id=run.id,
        payload={
            "tenant_id": run.tenant_id,
            "actor": user["username"],
            "action": stored_action,
            "revision": revision.revision_number,
            "reason": revision.reason,
            "corrected_fields": sorted(payload.corrections),
            "reconciliation_status": result.get("_reconciliation", {}).get("status") if stored_action == "RECONCILED" else None,
            "reconciliation_input_sha256": result.get("_reconciliation", {}).get("input_sha256") if stored_action == "RECONCILED" else None,
        },
    )
    return ReviewRevisionOut(
        revision=revision.revision_number,
        action=revision.action,
        actor=revision.actor,
        reason=revision.reason,
        result=result,
        created_at=revision.created_at,
    )


@router.get("/runs/{run_id}/export", response_model=RunExportResponse)
def export_run_output(
    run_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("Admin", "Approver", "Auditor")),
    accept_language: str | None = Header(default=None),
):
    lang = pick_lang(accept_language)
    run = get_run(db, run_id, tenant_id=user["tenant_id"])
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=t("run_not_found", lang))
    latest = _latest_review_revision(db, run_id=run.id, tenant_id=user["tenant_id"])
    if run.status not in {"SUCCESS", "WARN"} or not latest or latest.action != "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Latest review revision must be explicitly approved before export",
        )
    result_payload = json.loads(latest.result_json)
    duplicate_signal = _duplicate_signal(db, run)
    if _duplicate_review_required(duplicate_signal) and not _duplicate_disposition_matches(result_payload, duplicate_signal):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "duplicate_review_required", "duplicate_status": duplicate_signal["status"]},
        )

    append_audit_event(
        "run_exported",
        run_id=run.id,
        payload={
            "tenant_id": run.tenant_id,
            "requested_by": user["username"],
            "actor_roles": user["roles"],
            "status": run.status,
        },
    )
    result_payload.pop("_duplicate_review", None)
    return RunExportResponse(run_id=run.id, status=run.status, review_decision=latest.action, result=result_payload)
