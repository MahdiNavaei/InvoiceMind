from app.services.duplicates import build_duplicate_signal


def record(run_id, document_id, result=None, content_sha256=None):
    return {
        "run_id": run_id,
        "document_id": document_id,
        "result": result or {},
        "content_sha256": content_sha256,
    }


def invoice(*, vendor="Example Supply", invoice_no="EX-100", date="2026-03-14", currency="USD", total="125.50"):
    return {
        "vendor_name": vendor,
        "invoice_no": invoice_no,
        "invoice_date": date,
        "invoice_date_calendar": "gregorian",
        "currency": currency,
        "total": total,
    }


def test_normalized_vendor_invoice_identity_is_explainable_and_amount_is_decimal_exact():
    target = record("run-a", "doc-a", invoice(total="125.500"))
    previous = record("run-b", "doc-b", invoice(vendor="  EXAMPLE   SUPPLY ", total="125.50"))
    signal = build_duplicate_signal(target, [target, previous])

    assert signal["status"] == "POTENTIAL_MATCH"
    assert signal["candidate_count"] == 1
    candidate = signal["candidates"][0]
    assert candidate["match_types"] == ["normalized_invoice_identity"]
    assert "normalized_vendor_invoice_number_match" in candidate["reason_codes"]
    assert candidate["comparisons"]["total"] == {
        "status": "match",
        "current": "125.5",
        "candidate": "125.5",
    }


def test_different_identity_is_not_fuzzy_matched():
    target = record("run-a", "doc-a", invoice(), "a" * 64)
    other_vendor = record("run-b", "doc-b", invoice(vendor="Example Supplies"), "b" * 64)
    other_number = record("run-c", "doc-c", invoice(invoice_no="EX-101"), "c" * 64)

    signal = build_duplicate_signal(target, [other_vendor, other_number])
    assert signal["status"] == "NO_MATCH"
    assert signal["candidates"] == []


def test_missing_identity_is_not_reported_as_no_match():
    target = record("run-a", "doc-a", {"vendor_name": "Example Supply"})
    signal = build_duplicate_signal(target, [target])
    assert signal["status"] == "INSUFFICIENT_DATA"
    assert signal["candidate_count"] == 0


def test_exact_hash_detects_duplicate_even_when_extraction_is_incomplete():
    target = record("run-a", "doc-a", {}, "a" * 64)
    previous = record("run-b", "doc-b", {}, "a" * 64)

    signal = build_duplicate_signal(target, [target, previous])
    assert signal["status"] == "POTENTIAL_MATCH"
    assert signal["candidates"][0]["match_types"] == ["exact_content_hash"]


def test_same_document_replay_is_not_a_document_duplicate():
    target = record("run-a", "doc-a", invoice(), "a" * 64)
    replay = record("run-b", "doc-a", invoice(), "a" * 64)
    signal = build_duplicate_signal(target, [target, replay])
    assert signal["status"] == "NO_MATCH"


def test_currency_and_date_unit_mismatches_remain_visible():
    target = record("run-a", "doc-a", invoice(currency="TOMAN", date="1404/12/23"))
    previous = record("run-b", "doc-b", invoice(currency="IRR", date="1404-12-23"))
    signal = build_duplicate_signal(target, [target, previous])

    candidate = signal["candidates"][0]
    assert candidate["comparisons"]["currency"]["status"] == "different"
    assert candidate["comparisons"]["invoice_date"]["status"] == "match"


def test_comparison_limit_is_never_presented_as_a_clean_no_match():
    target = record("run-a", "doc-a", invoice())
    signal = build_duplicate_signal(target, [target], comparison_limited=True)
    assert signal["status"] == "COMPARISON_LIMITED"


def test_persian_digits_and_separators_normalize_without_currency_conversion():
    target = record("run-a", "doc-a", invoice(invoice_no="فاکتور-۱۲۳", date="۱۴۰۴/۱۲/۲۳"))
    previous = record("run-b", "doc-b", invoice(invoice_no="فاکتور123", date="1404-12-23"))
    signal = build_duplicate_signal(target, [target, previous])
    assert signal["status"] == "POTENTIAL_MATCH"
    assert signal["candidates"][0]["comparisons"]["invoice_date"]["status"] == "match"


def test_missing_historical_hash_is_reported_as_limited_not_clean():
    target = record("run-a", "doc-a", invoice(), "a" * 64)
    old_document = record("run-old", "doc-old", invoice(invoice_no="OTHER-200"), None)
    signal = build_duplicate_signal(target, [target, old_document])
    assert signal["status"] == "COMPARISON_LIMITED"
    assert signal["hash_comparison_available"] is False


def test_missing_hash_coverage_participates_in_disposition_fingerprint():
    target = record("run-a", "doc-a", invoice(), "a" * 64)
    first = record("run-old-1", "doc-old-1", invoice(invoice_no="OTHER-200"), None)
    second = record("run-old-2", "doc-old-2", invoice(invoice_no="OTHER-201"), None)
    one = build_duplicate_signal(target, [target, first])
    two = build_duplicate_signal(target, [target, first, second])
    assert one["status"] == "COMPARISON_LIMITED"
    assert one["analysis_fingerprint"] != two["analysis_fingerprint"]
