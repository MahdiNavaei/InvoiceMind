from app.services.extraction import (
    decide_final_status,
    required_field_coverage,
    run_ocr,
    run_structured_extraction,
    validate_result,
)


def test_missing_ocr_provider_does_not_invent_document_text_or_invoice_values():
    ocr = run_ocr("non_existing_invoice.png")
    assert ocr.provider == "unavailable"
    assert ocr.text == ""
    assert ocr.confidence == 0.0

    extracted = run_structured_extraction(
        text=ocr.text,
        filename="sample_invoice_fa.png",
        language="fa",
        file_path=None,
        ocr_confidence=ocr.confidence,
    )
    assert extracted.provider == "deterministic_rules"
    assert extracted.model_name == "not_invoked"
    assert extracted.confidence == 0.0
    assert extracted.result["schema_version"] == "invoice_v1"
    assert extracted.result["currency"] is None
    assert extracted.result["vendor_name"] is None
    assert extracted.result["invoice_no"] is None
    assert extracted.result["invoice_date"] is None
    assert extracted.result["subtotal"] is None
    assert extracted.result["tax"] is None
    assert extracted.result["total"] is None
    assert all(not evidence for evidence in extracted.result["field_evidence"].values())


def test_rule_extraction_keeps_only_source_values_and_field_quotes():
    text = (
        "Vendor: Northwind Supplies\n"
        "Invoice No: NW-204\n"
        "Invoice Date: 2026-02-09\n"
        "Subtotal: 100.00 USD\n"
        "Tax: 8.00 USD\n"
        "Total: 108.00 USD"
    )
    extracted = run_structured_extraction(
        text=text,
        filename="invoice.pdf",
        language="en",
        file_path=None,
        ocr_confidence=0.99,
    )
    assert extracted.result["vendor_name"] == "Northwind Supplies"
    assert extracted.result["invoice_no"] == "NW-204"
    assert extracted.result["invoice_date"] == "2026-02-09"
    assert extracted.result["total"] == "108"
    assert extracted.result["currency"] == "USD"
    assert extracted.result["currency_unit"] == "USD"
    assert extracted.result["invoice_date_calendar"] == "gregorian"
    assert extracted.confidence == 0.0
    assert extracted.result["field_evidence"]["total"][0]["snippet"] == "Total: 108.00 USD"
    assert extracted.result["field_evidence"]["total"][0]["region"]["kind"] == "text_span"


def test_validate_and_quality_gate_flags_needs_review_on_low_confidence():
    result = {
        "schema_version": "invoice_v1",
        "vendor_name": "",
        "invoice_no": "",
        "invoice_date": "",
        "subtotal": 100,
        "tax": 9,
        "total": 109,
        "currency": "",
        "evidence": [],
    }
    issues = validate_result(result, extraction_confidence=0.3, ocr_confidence=0.2)
    status, reasons = decide_final_status(
        result,
        issues,
        extraction_confidence=0.3,
        ocr_confidence=0.2,
    )
    assert any(issue["code"] == "MISSING_REQUIRED_FIELDS" for issue in issues)
    assert status == "NEEDS_REVIEW"
    assert "LOW_OCR_CONFIDENCE" in reasons


def test_total_mismatch_is_warning_and_maps_to_warn_status():
    result = {
        "schema_version": "invoice_v1",
        "vendor_name": "Sample Vendor",
        "invoice_no": "INV-100",
        "invoice_date": "2026-02-09",
        "subtotal": 100,
        "tax": 8,
        "total": 150,
        "currency": "USD",
        "currency_unit": "USD",
        "evidence": [],
    }
    assert required_field_coverage(result) == 1.0
    issues = validate_result(result, extraction_confidence=0.9, ocr_confidence=0.9)
    status, reasons = decide_final_status(
        result,
        issues,
        extraction_confidence=0.9,
        ocr_confidence=0.9,
    )
    assert any(issue["code"] == "TOTAL_MISMATCH" for issue in issues)
    assert status == "WARN"
    assert reasons == ["NON_CRITICAL_VALIDATION_ISSUES"]


def test_persian_digits_jalali_date_and_toman_are_preserved():
    result = run_structured_extraction(
        text="فروشنده: نمونه\nشماره فاکتور: ۱۲۳\nتاریخ فاکتور: ۱۴۰۳/۰۱/۰۲\nجمع کل: ۱,۲۰۰ تومان",
        filename="invoice.txt",
        language="fa",
        ocr_confidence=1.0,
    ).result
    assert result["invoice_no"] == "123"
    assert result["invoice_date"] == "1403-01-02"
    assert result["invoice_date_calendar"] == "jalali"
    assert result["total"] == "1200"
    assert result["currency"] == "IRR"
    assert result["currency_unit"] == "toman"


def test_mixed_currency_and_missing_amount_are_not_resolved_by_guessing():
    mixed = run_structured_extraction(
        text="Total: 10 USD\nAmount: 100 toman",
        filename="invoice.txt",
        language="mixed",
        ocr_confidence=1.0,
    ).result
    assert mixed["currency"] is None
    assert mixed["currency_unit"] is None

    missing = run_structured_extraction(
        text="Vendor: Example Supply\nInvoice No: EX-9",
        filename="invoice.txt",
        language="en",
        ocr_confidence=1.0,
    ).result
    assert missing["total"] is None


def test_explicit_labelled_invoice_line_is_parsed_with_source_evidence():
    source_line = "Item: Widget A | Quantity: 2 | Unit Price: 10.00 | Amount: 20.00"
    extracted = run_structured_extraction(
        text="Vendor: Example Supply\nInvoice No: EX-10\nTotal: 20.00 USD\n" + source_line,
        filename="synthetic-lines.pdf",
        language="en",
        file_path=None,
        ocr_confidence=0.99,
    )
    assert extracted.result["line_items"] == [{
        "description": "Widget A", "quantity": "2", "unit_price": "10", "amount": "20"
    }]
    for field in ("description", "quantity", "unit_price", "amount"):
        evidence = extracted.result["field_evidence"][f"line_items.0.{field}"]
        assert evidence and evidence[0]["snippet"] == source_line
        assert evidence[0]["region"]["kind"] == "text_span"


def test_malformed_explicit_invoice_line_is_not_silently_ignored():
    extracted = run_structured_extraction(
        text="Item: Widget A | Quantity: 2 | Unit Price: 10.00 | Amount: 2,00.00",
        filename="synthetic-lines.pdf",
        language="en",
        file_path=None,
        ocr_confidence=0.99,
    )
    assert extracted.result["line_items"] == []
    assert extracted.result["line_items_parse_issues"] == ["unsupported_or_ambiguous_invoice_line_format"]


def test_e2e_invoice_monetary_quotes_are_bound_to_their_labels_and_match_po():
    from app.schemas import GoodsReceiptInput, PurchaseOrderInput
    from app.services.extraction import run_structured_extraction
    from app.services.reconciliation import reconcile_invoice

    source = (
        "Vendor: Example Supply\nInvoice No: EX-E2E-100\nInvoice Date: 2026-03-14\n"
        "Item: Widget A | Quantity: 10 | Unit Price: 10.00 | Amount: 100.00\n"
        "Subtotal: 100.00 USD\nDiscount: 0.00 USD\nTax: 25.50 USD\nTotal: 125.50 USD"
    )
    result = run_structured_extraction(text=source, filename="synthetic.pdf", language="en", file_path=None).result
    po = PurchaseOrderInput.model_validate({"reference":"PO-E2E-100","currency":"USD","currency_unit":"USD",
        "lines":[{"line_number":1,"description":"Widget A","quantity":"10","unit_price":"10.00","amount":"100.00"}]})
    gr = GoodsReceiptInput.model_validate({"reference":"GR-E2E-100","purchase_order_reference":"PO-E2E-100",
        "lines":[{"purchase_order_line_number":1,"received_quantity":"10"}]})
    assert result["field_evidence"]["subtotal"][0]["snippet"] == "Subtotal: 100.00 USD"
    assert result["field_evidence"]["discount"][0]["snippet"] == "Discount: 0.00 USD"
    assert reconcile_invoice(result, po, gr)["status"] == "FULL_MATCH"
    result["field_evidence"]["discount"] = [{"snippet":"Invoice No: EX-E2E-100"}]
    assert reconcile_invoice(result, po, gr)["status"] == "INSUFFICIENT_EVIDENCE"


def test_monetary_evidence_requires_one_well_formed_nonnegative_grouped_value():
    from app.services.extraction import _find_monetary_evidence

    page = [{"page": 1, "text": "Subtotal: 1,000.00 USD"}]
    assert _find_monetary_evidence("subtotal", "1000", page)[0]["snippet"] == "Subtotal: 1,000.00 USD"
    assert _find_monetary_evidence("subtotal", "1000", [{"page": 1, "text": "Subtotal: 1,00.00 USD"}]) == []
    assert _find_monetary_evidence("discount", "-1", [{"page": 1, "text": "Discount: -1.00 USD"}]) == []
    assert _find_monetary_evidence("tax", "1", [{"page": 1, "text": "Tax: 1.00 or 2.00 USD"}]) == []
