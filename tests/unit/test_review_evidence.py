from app.routers.runs import _approval_blockers, _correction_supported


def test_money_correction_requires_matching_labeled_amount_token():
    assert _correction_supported("total", "125.50", "Total: 125.50 USD")
    assert not _correction_supported("total", "12", "Total: 125.50 USD")
    assert not _correction_supported("total", "100", "Invoice No: TEST-100")


def test_text_and_currency_corrections_require_relevant_labels():
    assert _correction_supported("vendor_name", "Example Supply", "Vendor: Example Supply")
    assert not _correction_supported("vendor_name", "USD", "Total: 125.50 USD")
    assert _correction_supported("currency", "USD", "Total: 125.50 USD")
    assert not _correction_supported("currency", "EUR", "Total: 125.50 USD")
    assert _correction_supported("currency_unit", "toman", "مبلغ کل: ۱۲۵ تومان")
    assert not _correction_supported("currency_unit", "toman", "Total: 125.00 USD")


def test_approval_requires_critical_values_with_matching_evidence():
    result = {
        "vendor_name": "Example Supply",
        "invoice_no": "EX-100",
        "invoice_date": "2026-03-14",
        "total": "125.50",
        "currency": "USD",
        "currency_unit": "USD",
        "subtotal": "100",
        "tax": "25.50",
        "discount": "0",
        "field_evidence": {
            "vendor_name": [{"snippet": "Vendor: Example Supply"}],
            "invoice_no": [{"snippet": "Invoice No: EX-100"}],
            "invoice_date": [{"snippet": "Invoice Date: 2026-03-14"}],
            "total": [{"snippet": "Total: 125.50 USD"}],
            "currency": [{"snippet": "Total: 125.50 USD"}],
            "currency_unit": [{"snippet": "Total: 125.50 USD"}],
        },
    }
    assert _approval_blockers(result) == []


def test_approval_rejects_missing_evidence_and_inconsistent_totals():
    result = {
        "vendor_name": "Example Supply",
        "invoice_no": "EX-100",
        "invoice_date": "2026-03-14",
        "total": "125.50",
        "currency": "USD",
        "currency_unit": "USD",
        "subtotal": "100",
        "tax": "25.50",
        "discount": "0",
        "field_evidence": {
            "vendor_name": [{"snippet": "Total: 125.50 USD"}],
            "invoice_no": [{"snippet": "Invoice No: EX-100"}],
            "invoice_date": [{"snippet": "Invoice Date: 2026-03-14"}],
            "total": [{"snippet": "Total: 125.50 USD"}],
            "currency": [{"snippet": "Total: 125.50 USD"}],
            "currency_unit": [{"snippet": "Total: 125.50 USD"}],
        },
    }
    blockers = _approval_blockers(result)
    assert "vendor_name_evidence" in blockers
    result["field_evidence"]["vendor_name"] = [{"snippet": "Vendor: Example Supply"}]
    result["tax"] = "25"
    assert "amount_arithmetic_mismatch" in _approval_blockers(result)
