from app.services.duplicates import _amount_key, _date_key, build_duplicate_signal


def record(run_id, document_id, result=None, content_sha256=None):
    return {
        "run_id": run_id,
        "document_id": document_id,
        "result": result or {},
        "content_sha256": content_sha256,
    }


def invoice(*, vendor="Example Supply", invoice_no="EX-100", date="2026-03-14", calendar="gregorian", currency="USD", total="125.50"):
    return {
        "vendor_name": vendor,
        "invoice_no": invoice_no,
        "invoice_date": date,
        "invoice_date_calendar": calendar,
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
    target = record("run-a", "doc-a", invoice(currency="TOMAN", date="۱۴۰۴/۱۲/۲۳", calendar="jalali"))
    previous = record("run-b", "doc-b", invoice(currency="IRR", date="1404-12-23", calendar="jalali"))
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


def test_delimited_gregorian_dates_do_not_collapse_ambiguous_digit_sequences():
    jan_11 = _date_key({"invoice_date": "2026-1-11", "invoice_date_calendar": "gregorian"})
    nov_1 = _date_key({"invoice_date": "2026-11-1", "invoice_date_calendar": "gregorian"})
    assert jan_11 == "gregorian:2026-01-11"
    assert nov_1 == "gregorian:2026-11-01"
    assert jan_11 != nov_1

    target = record("run-date-a", "doc-date-a", invoice(date="2026-1-11"))
    candidate = record("run-date-b", "doc-date-b", invoice(date="2026-11-1"))
    signal = build_duplicate_signal(target, [target, candidate])
    assert signal["candidates"][0]["comparisons"]["invoice_date"]["status"] == "different"


def test_date_normalization_requires_valid_delimiters_and_explicit_calendar():
    assert _date_key({"invoice_date": "2026111", "invoice_date_calendar": "gregorian"}) is None
    assert _date_key({"invoice_date": "2026-1/11", "invoice_date_calendar": "gregorian"}) is None
    assert _date_key({"invoice_date": "2026-13-1", "invoice_date_calendar": "gregorian"}) is None
    assert _date_key({"invoice_date": "2026-02-30", "invoice_date_calendar": "gregorian"}) is None
    assert _date_key({"invoice_date": "2026-01-11", "invoice_date_calendar": None}) is None
    assert _date_key({"invoice_date": "1404/12/23", "invoice_date_calendar": "jalali"}) == "jalali:1404-12-23"
    assert _date_key({"invoice_date": "۱۴۰۴-۱۲-۲۳", "invoice_date_calendar": "jalali"}) == "jalali:1404-12-23"
    assert _date_key({"invoice_date": "1404/13/1", "invoice_date_calendar": "jalali"}) is None


def test_amount_canonicalization_is_exact_for_large_finite_decimals():
    left = _amount_key("12345678901234567890123456789.01")
    right = _amount_key("12345678901234567890123456789.02")
    assert left == "12345678901234567890123456789.01"
    assert right == "12345678901234567890123456789.02"
    assert left != right
    assert _amount_key("123.4500") == "123.45"
    assert _amount_key("0.0000") == "0"


def test_amount_canonicalization_rejects_invalid_and_unbounded_values():
    assert _amount_key("1e100000") is None
    assert _amount_key("1e-100000") is None
    assert _amount_key("12,34.5") is None
    assert _amount_key("NaN") is None
    assert _amount_key(float("1.25")) is None


def test_delimited_gregorian_dates_do_not_collapse_ambiguous_digit_sequences():
    jan_11 = _date_key({"invoice_date": "2026-1-11", "invoice_date_calendar": "gregorian"})
    nov_1 = _date_key({"invoice_date": "2026-11-1", "invoice_date_calendar": "gregorian"})
    assert jan_11 == "gregorian:2026-01-11"
    assert nov_1 == "gregorian:2026-11-01"
    assert jan_11 != nov_1

    target = record("run-date-a", "doc-date-a", invoice(date="2026-1-11"))
    candidate = record("run-date-b", "doc-date-b", invoice(date="2026-11-1"))
    signal = build_duplicate_signal(target, [target, candidate])
    assert signal["candidates"][0]["comparisons"]["invoice_date"]["status"] == "different"


def test_date_normalization_requires_valid_delimiters_and_explicit_calendar():
    assert _date_key({"invoice_date": "2026111", "invoice_date_calendar": "gregorian"}) is None
    assert _date_key({"invoice_date": "2026-1/11", "invoice_date_calendar": "gregorian"}) is None
    assert _date_key({"invoice_date": "2026-13-1", "invoice_date_calendar": "gregorian"}) is None
    assert _date_key({"invoice_date": "2026-02-30", "invoice_date_calendar": "gregorian"}) is None
    assert _date_key({"invoice_date": "2026-01-11", "invoice_date_calendar": None}) is None
    assert _date_key({"invoice_date": "1404/12/23", "invoice_date_calendar": "jalali"}) == "jalali:1404-12-23"
    assert _date_key({"invoice_date": "۱۴۰۴-۱۲-۲۳", "invoice_date_calendar": "jalali"}) == "jalali:1404-12-23"
    assert _date_key({"invoice_date": "1404/13/1", "invoice_date_calendar": "jalali"}) is None


def test_amount_canonicalization_is_exact_for_large_finite_decimals():
    left = _amount_key("12345678901234567890123456789.01")
    right = _amount_key("12345678901234567890123456789.02")
    assert left == "12345678901234567890123456789.01"
    assert right == "12345678901234567890123456789.02"
    assert left != right
    assert _amount_key("123.4500") == "123.45"
    assert _amount_key("0.0000") == "0"


def test_amount_canonicalization_rejects_invalid_and_unbounded_values():
    assert _amount_key("1e100000") is None
    assert _amount_key("1e-100000") is None
    assert _amount_key("12,34.5") is None
    assert _amount_key("NaN") is None
    assert _amount_key(float("1.25")) is None
