from app.services.review_policy import evaluate_review_decision


def _evidence(snippet: str) -> list[dict]:
    return [{"page": 1, "snippet": snippet, "region": {"kind": "text_span", "start": 0, "end": len(snippet)}}]


def _good_result() -> dict:
    return {
        "invoice_no": "INV-100",
        "invoice_date": "2026-02-09",
        "vendor_name": "Sample Vendor",
        "currency": "USD",
        "currency_unit": "USD",
        "subtotal": 100.0,
        "tax": 8.0,
        "total": 108.0,
        "field_evidence": {
            "invoice_no": _evidence("INV-100"),
            "invoice_date": _evidence("2026-02-09"),
            "vendor_name": _evidence("Sample Vendor"),
            "currency": _evidence("USD"),
            "currency_unit": _evidence("USD"),
            "total": _evidence("108.0"),
            "subtotal": _evidence("Subtotal: 100.0"),
            "tax": _evidence("Tax: 8.0"),
        },
    }


def test_review_policy_auto_approved_when_all_gates_pass():
    decision = evaluate_review_decision(
        result=_good_result(),
        issues=[],
        extraction_confidence=0.95,
        ocr_confidence=0.93,
        quality_tier="HIGH",
        quality_score=0.91,
    )
    assert decision["decision"] == "AUTO_APPROVED"
    assert decision["reason_codes"] == []


def test_review_policy_required_field_missing():
    result = _good_result()
    result["invoice_no"] = ""
    decision = evaluate_review_decision(
        result=result,
        issues=[],
        extraction_confidence=0.95,
        ocr_confidence=0.93,
        quality_tier="HIGH",
        quality_score=0.91,
    )
    assert decision["decision"] == "NEEDS_REVIEW"
    assert "REQ_FIELD_MISSING" in decision["reason_codes"]


def test_review_policy_low_quality_escalation():
    decision = evaluate_review_decision(
        result=_good_result(),
        issues=[],
        extraction_confidence=0.45,
        ocr_confidence=0.40,
        quality_tier="LOW",
        quality_score=0.32,
    )
    assert decision["decision"] == "NEEDS_REVIEW"
    assert "LOW_QUALITY_INPUT" in decision["reason_codes"]

def test_generic_page_evidence_cannot_auto_approve_invoice_values():
    result = _good_result()
    result["evidence"] = [{"page": 1, "snippet": "entire document"}]
    result["field_evidence"]["total"] = [{"page": 1}]
    decision = evaluate_review_decision(
        result=result,
        issues=[],
        extraction_confidence=0.95,
        ocr_confidence=0.93,
        quality_tier="HIGH",
        quality_score=0.91,
    )
    assert decision["decision"] == "NEEDS_REVIEW"
    assert "EVIDENCE_INSUFFICIENT" in decision["reason_codes"]


def test_each_present_monetary_field_requires_its_own_quote():
    result = _good_result()
    result["subtotal"] = 100.0
    result["tax"] = 8.0
    result["field_evidence"]["subtotal"] = _evidence("Subtotal: 100.00 USD")
    result["field_evidence"]["tax"] = []
    decision = evaluate_review_decision(
        result=result,
        issues=[],
        extraction_confidence=0.95,
        ocr_confidence=0.93,
        quality_tier="HIGH",
        quality_score=0.91,
    )
    assert decision["decision"] == "NEEDS_REVIEW"
    assert "EVIDENCE_INSUFFICIENT" in decision["reason_codes"]
