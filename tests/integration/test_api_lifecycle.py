import os
import base64
import shutil
import time
from pathlib import Path

os.environ["INVOICEMIND_DB_URL"] = "sqlite:///./test_invoicemind.db"
os.environ["INVOICEMIND_STORAGE_ROOT"] = "./test_storage"
os.environ["INVOICEMIND_JWT_SECRET"] = "test-secret"
os.environ["INVOICEMIND_BOOTSTRAP_USERS_JSON"] = "[{\"username\":\"admin\",\"password\":\"Test-admin-password-2026\",\"tenant_id\":\"default\",\"roles\":[\"Admin\"]},{\"username\":\"reviewer\",\"password\":\"Test-reviewer-password-2026\",\"tenant_id\":\"default\",\"roles\":[\"Reviewer\"]},{\"username\":\"approver\",\"password\":\"Test-approver-password-2026\",\"tenant_id\":\"default\",\"roles\":[\"Approver\"]},{\"username\":\"viewer\",\"password\":\"Test-viewer-password-2026\",\"tenant_id\":\"default\",\"roles\":[\"Viewer\"]},{\"username\":\"reader\",\"password\":\"Test-reader-password-2026\",\"tenant_id\":\"default\",\"roles\":[\"Viewer\"]},{\"username\":\"auditor\",\"password\":\"Test-auditor-password-2026\",\"tenant_id\":\"default\",\"roles\":[\"Auditor\"]},{\"username\":\"auditor-b\",\"password\":\"Test-auditor-password-2026\",\"tenant_id\":\"tenant-b\",\"roles\":[\"Auditor\"]}]"

db_path = Path("test_invoicemind.db")
if db_path.exists():
    db_path.unlink()
storage_path = Path("test_storage")
if storage_path.exists():
    shutil.rmtree(storage_path, ignore_errors=True)

from fastapi.testclient import TestClient

from app.main import create_app
from app.config import settings
import app.orchestrator as orchestrator


object.__setattr__(settings, "bootstrap_users_json", os.environ["INVOICEMIND_BOOTSTRAP_USERS_JSON"] )
client = TestClient(create_app())


def auth_header(username: str = "admin", password: str = "Test-admin-password-2026") -> dict:
    r = client.post("/v1/auth/token", json={"username": username, "password": password})
    assert r.status_code == 200
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def valid_png_payload() -> bytes:
    return base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO7Z6wAAAABJRU5ErkJggg==")


def test_full_run_lifecycle():
    headers = auth_header()
    payload = valid_png_payload()
    up = client.post(
        "/v1/documents",
        content=payload,
        headers={
            **headers,
            "Content-Type": "application/octet-stream",
            "X-Filename": "sample_invoice.png",
            "X-Content-Type": "image/png",
        },
    )
    assert up.status_code == 200
    doc_id = up.json()["id"]

    r = client.post(f"/v1/documents/{doc_id}/runs", headers={**headers, "Idempotency-Key": "idem-1"})
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    # idempotency check
    r2 = client.post(f"/v1/documents/{doc_id}/runs", headers={**headers, "Idempotency-Key": "idem-1"})
    assert r2.status_code == 200
    assert r2.json()["run_id"] == run_id

    # poll for completion
    deadline = time.time() + 8
    state = "QUEUED"
    while time.time() < deadline:
        g = client.get(f"/v1/runs/{run_id}", headers=headers)
        assert g.status_code == 200
        state = g.json()["status"]
        if state in {"SUCCESS", "WARN", "FAILED", "CANCELLED", "NEEDS_REVIEW"}:
            break
        time.sleep(0.2)
    assert state == "FAILED"
    failed = client.get(f"/v1/runs/{run_id}", headers=headers).json()
    assert failed["error_code"] == "OCR_UNAVAILABLE"

    replay = client.post(f"/v1/runs/{run_id}/replay", headers=headers)
    assert replay.status_code == 200


def test_cancel_flow():
    headers = auth_header()
    payload = valid_png_payload()
    up = client.post(
        "/v1/documents",
        content=payload,
        headers={
            **headers,
            "Content-Type": "application/octet-stream",
            "X-Filename": "sample_invoice2.png",
            "X-Content-Type": "image/png",
        },
    )
    doc_id = up.json()["id"]

    run = client.post(f"/v1/documents/{doc_id}/runs", headers=headers)
    run_id = run.json()["run_id"]

    c = client.post(f"/v1/runs/{run_id}/cancel", headers=headers)
    assert c.status_code == 200


def test_backpressure_rejects_when_queue_is_full():
    headers = auth_header()
    old_mode = settings.execution_mode
    old_reject = settings.queue_reject_depth
    old_warn = settings.queue_warn_depth

    object.__setattr__(settings, "execution_mode", "worker")
    object.__setattr__(settings, "queue_reject_depth", 1)
    object.__setattr__(settings, "queue_warn_depth", 0)

    try:
        sample = valid_png_payload()
        up1 = client.post(
            "/v1/documents",
            content=sample,
            headers={
                **headers,
                "Content-Type": "application/octet-stream",
                "X-Filename": "bp_1.png",
                "X-Content-Type": "image/png",
            },
        )
        up2 = client.post(
            "/v1/documents",
            content=sample,
            headers={
                **headers,
                "Content-Type": "application/octet-stream",
                "X-Filename": "bp_2.png",
                "X-Content-Type": "image/png",
            },
        )
        assert up1.status_code == 200
        assert up2.status_code == 200

        r1 = client.post(f"/v1/documents/{up1.json()['id']}/runs", headers=headers)
        assert r1.status_code == 200

        r2 = client.post(f"/v1/documents/{up2.json()['id']}/runs", headers=headers)
        assert r2.status_code == 429

        # drain queued run manually so this test does not leave shared state behind
        orchestrator.process_run(r1.json()["run_id"], "test-backpressure")
    finally:
        object.__setattr__(settings, "execution_mode", old_mode)
        object.__setattr__(settings, "queue_reject_depth", old_reject)
        object.__setattr__(settings, "queue_warn_depth", old_warn)


def test_retry_on_transient_ocr_failure():
    headers = auth_header()
    sample = valid_png_payload()
    up = client.post(
        "/v1/documents",
        content=sample,
        headers={
            **headers,
            "Content-Type": "application/octet-stream",
            "X-Filename": "retry_ocr.png",
            "X-Content-Type": "image/png",
        },
    )
    assert up.status_code == 200

    original_run_ocr = orchestrator.run_ocr
    state = {"attempt": 0}

    def flaky_run_ocr(file_path: str, filename: str | None = None):
        if state["attempt"] == 0:
            state["attempt"] += 1
            raise orchestrator.StageExecutionError("OCR_TIMEOUT", retryable=True, detail="simulated transient timeout")
        return original_run_ocr(file_path, filename)

    orchestrator.run_ocr = flaky_run_ocr
    try:
        run_resp = client.post(f"/v1/documents/{up.json()['id']}/runs", headers=headers)
        assert run_resp.status_code == 200
        run_id = run_resp.json()["run_id"]

        deadline = time.time() + 8
        while time.time() < deadline:
            g = client.get(f"/v1/runs/{run_id}", headers=headers)
            assert g.status_code == 200
            state_now = g.json()["status"]
            if state_now in {"SUCCESS", "WARN", "NEEDS_REVIEW", "FAILED", "CANCELLED"}:
                break
            time.sleep(0.2)

        data = client.get(f"/v1/runs/{run_id}", headers=headers).json()
        assert data["status"] == "FAILED"
        assert data["error_code"] == "OCR_UNAVAILABLE"
        ocr_attempts = [s for s in data["stages"] if s["stage_name"] == "OCR"]
        assert len(ocr_attempts) >= 2
    finally:
        orchestrator.run_ocr = original_run_ocr


def test_sessions_are_revocable_and_users_are_tenant_scoped():
    login = client.post("/v1/auth/token", json={"username": "admin", "password": "wrong-password"})
    assert login.status_code == 401
    headers = auth_header()
    assert client.get("/v1/health", headers=headers).status_code in {200, 404}
    logout = client.post("/v1/auth/logout", headers=headers)
    assert logout.status_code == 200
    assert client.get("/v1/audit/events", headers=headers).status_code == 401


def test_cross_tenant_document_and_run_access_are_hidden():
    owner = auth_header()
    upload = client.post("/v1/documents", content=valid_png_payload(), headers={
        **owner, "Content-Type":"application/octet-stream", "X-Filename":"tenant-a.png", "X-Content-Type":"image/png"})
    assert upload.status_code == 200
    doc_id = upload.json()["id"]
    run = client.post(f"/v1/documents/{doc_id}/runs", headers=owner)
    assert run.status_code == 200
    other = auth_header("auditor-b", "Test-auditor-password-2026")
    assert client.get(f"/v1/documents/{doc_id}", headers=other).status_code == 404
    assert client.get(f"/v1/runs/{run.json()['run_id']}", headers=other).status_code == 404
    other_runs = client.get("/v1/runs?limit=500", headers=other).json()["items"]
    assert all(item["run_id"] != run.json()["run_id"] for item in other_runs)
    assert client.get(f"/v1/runs/{run.json()['run_id']}/review", headers=other).status_code == 404
    assert client.get(f"/v1/runs/{run.json()['run_id']}/export", headers=other).status_code == 404
    tenant_a_events = client.get("/v1/audit/events?limit=1000", headers=owner).json()["items"]
    tenant_b_events = client.get("/v1/audit/events?limit=1000", headers=other).json()["items"]
    assert any(event.get("run_id") == run.json()["run_id"] for event in tenant_a_events)
    assert all(event.get("run_id") != run.json()["run_id"] for event in tenant_b_events)


def test_passwords_are_stored_as_hashes():
    from app.database import SessionLocal
    from app.models import User
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.username == "admin").one()
        assert admin.password_hash.startswith("pbkdf2_sha256$")
        assert "Test-admin-password-2026" not in admin.password_hash
    finally:
        db.close()


def _synthetic_text_pdf(lines: list[str]) -> bytes:
    text_ops = ["BT /F1 11 Tf 72 740 Td"]
    for index, line in enumerate(lines):
        if index:
            text_ops.append("0 -18 Td")
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        text_ops.append(f"({escaped}) Tj")
    text_ops.append("ET")
    stream = " ".join(text_ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)


def test_synthetic_pdf_review_correction_approval_and_export_revision_gate():
    reviewer = auth_header("reviewer", "Test-reviewer-password-2026")
    approver = auth_header("approver", "Test-approver-password-2026")
    lines = [
        "Vendor: Example Supply",
        "Invoice No: EX-100",
        "Invoice Date: 2026-03-14",
        "Subtotal: 100.00 USD",
        "Tax: 25.50 USD",
        "Total: 125.50 USD",
    ]
    upload = client.post("/v1/documents", content=_synthetic_text_pdf(lines), headers={
        **reviewer, "Content-Type": "application/octet-stream", "X-Filename": "synthetic-review.pdf", "X-Content-Type": "application/pdf"})
    assert upload.status_code == 200
    run_response = client.post(f"/v1/documents/{upload.json()['id']}/runs", headers=reviewer)
    assert run_response.status_code == 200
    run_id = run_response.json()["run_id"]

    deadline = time.time() + 8
    run = None
    while time.time() < deadline:
        response = client.get(f"/v1/runs/{run_id}", headers=reviewer)
        assert response.status_code == 200
        run = response.json()
        if run["status"] in {"SUCCESS", "WARN", "NEEDS_REVIEW", "FAILED", "CANCELLED"}:
            break
        time.sleep(0.1)
    assert run and run["status"] in {"SUCCESS", "WARN", "NEEDS_REVIEW"}
    source = client.get(f"/v1/runs/{run_id}/source", headers=reviewer)
    assert source.status_code == 200
    assert "Total: 125.50 USD" in source.json()["pages"][0]["text"]

    page_text = source.json()["pages"][0]["text"]
    corrections = {}
    for field_name, value, quote in [
        ("vendor_name", "Example Supply", "Vendor: Example Supply"),
        ("invoice_no", "EX-100", "Invoice No: EX-100"),
        ("invoice_date", "2026-03-14", "Invoice Date: 2026-03-14"),
        ("total", "125.50", "Total: 125.50 USD"),
        ("currency", "USD", "Total: 125.50 USD"),
        ("currency_unit", "USD", "Total: 125.50 USD"),
    ]:
        start = page_text.index(quote)
        corrections[field_name] = {"value": value, "page": 1, "quote": quote, "start": start, "end": start + len(quote)}
    corrected = client.post(f"/v1/runs/{run_id}/review", headers=reviewer, json={
        "action":"CORRECT", "reason":"Confirm critical fields against source", "expected_revision":0,
        "corrections": corrections
    })
    assert corrected.status_code == 200
    assert corrected.json()["revision"] == 1

    stale = client.post(f"/v1/runs/{run_id}/review", headers=approver, json={
        "action":"APPROVE", "reason":"Stale approval", "expected_revision":0})
    assert stale.status_code == 409

    approved = client.post(f"/v1/runs/{run_id}/review", headers=approver, json={
        "action":"APPROVE", "reason":"Evidence and totals checked", "expected_revision":1})
    assert approved.status_code == 200
    assert approved.json()["action"] == "APPROVED"
    assert client.get(f"/v1/runs/{run_id}/export", headers=approver).status_code == 200

    total_quote = "Total: 125.50 USD"
    page_text = source.json()["pages"][0]["text"]
    after_approval = client.post(f"/v1/runs/{run_id}/review", headers=reviewer, json={
        "action":"CORRECT", "reason":"Recheck total after approval", "expected_revision":2,
        "corrections":{"total":{"value":"125.50","page":1,"quote":total_quote,"start":page_text.index(total_quote),"end":page_text.index(total_quote)+len(total_quote)}}
    })
    assert after_approval.status_code == 200
    assert after_approval.json()["action"] == "CORRECTED"
    assert client.get(f"/v1/runs/{run_id}/export", headers=approver).status_code == 409

    rejected = client.post(f"/v1/runs/{run_id}/review", headers=approver, json={
        "action":"REJECT", "reason":"Document needs replacement", "expected_revision":3})
    assert rejected.status_code == 200
    assert rejected.json()["action"] == "REJECTED"
    assert client.get(f"/v1/runs/{run_id}/export", headers=approver).status_code == 409
