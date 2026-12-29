from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any


def _text_key(value: Any) -> str | None:
    if value is None:
        return None
    digit_translation = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    normalized = unicodedata.normalize("NFKC", str(value)).translate(digit_translation).casefold().strip()
    key = "".join(character for character in normalized if character.isalnum())
    return key or None


def _currency_key(result: dict[str, Any]) -> str | None:
    raw = result.get("currency_unit") or result.get("currency")
    value = _text_key(raw)
    if not value:
        return None
    if value in {"irr", "rial", "rials", "riyal", "riyals", "ریال"}:
        return "IRR"
    if value in {"toman", "tomans", "تومان"}:
        return "TOMAN"
    return value.upper()


def _amount_key(value: Any) -> str | None:
    if value is None or isinstance(value, (bool, float)):
        return None
    raw = unicodedata.normalize("NFKC", str(value)).translate(
        str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    ).strip()
    if not raw or len(raw) > 128:
        return None
    if not re.fullmatch(r"[+-]?(?:(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d*)?|\\.\\d+)(?:[eE][+-]?\\d+)?", raw):
        return None
    try:
        amount = Decimal(raw.replace(",", ""))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None

    sign, digits, exponent = amount.as_tuple()
    if len(digits) > 64 or abs(exponent) > 64:
        return None
    if not any(digits):
        return "0"
    if len(digits) + exponent - 1 > 64:
        return None

    exact_digits = list(digits)
    while len(exact_digits) > 1 and exact_digits[-1] == 0:
        exact_digits.pop()
        exponent += 1
    if abs(exponent) > 64:
        return None
    coefficient = "".join(str(digit) for digit in exact_digits)
    if exponent >= 0:
        canonical = coefficient + ("0" * exponent)
    else:
        point = len(coefficient) + exponent
        if point > 0:
            canonical = coefficient[:point] + "." + coefficient[point:]
        else:
            canonical = "0." + ("0" * -point) + coefficient
    if len(canonical) > 128:
        return None
    return ("-" if sign else "") + canonical


def _date_key(result: dict[str, Any]) -> str | None:
    value = result.get("invoice_date")
    calendar = _text_key(result.get("invoice_date_calendar"))
    if not isinstance(value, str) or calendar not in {"gregorian", "jalali"}:
        return None
    digit_translation = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    raw = unicodedata.normalize("NFKC", value).translate(digit_translation).strip()
    match = re.fullmatch(r"(\\d{4})([-/])(\\d{1,2})\\2(\\d{1,2})", raw)
    if not match:
        return None
    year, _, month, day = match.groups()
    year_value, month_value, day_value = int(year), int(month), int(day)
    if calendar == "gregorian":
        try:
            from datetime import date
            date(year_value, month_value, day_value)
        except ValueError:
            return None
    else:
        if not 1300 <= year_value <= 1499 or not 1 <= month_value <= 12:
            return None
        month_days = 31 if month_value <= 6 else 30
        if month_value == 12:
            month_days = 30
        if not 1 <= day_value <= month_days:
            return None
    return f"{calendar}:{year_value:04d}-{month_value:02d}-{day_value:02d}"


def _value_keys(result: dict[str, Any]) -> dict[str, str | None]:
    return {
        "vendor_name": _text_key(result.get("vendor_name")),
        "invoice_no": _text_key(result.get("invoice_no")),
        "invoice_date": _date_key(result),
        "currency": _currency_key(result),
        "total": _amount_key(result.get("total")),
    }


def build_duplicate_signal(
    target: dict[str, Any],
    records: list[dict[str, Any]],
    *,
    comparison_limited: bool = False,
) -> dict[str, Any]:
    target_result = target.get("result") if isinstance(target.get("result"), dict) else {}
    target_keys = _value_keys(target_result)
    target_hash = target.get("content_sha256")
    candidates: list[dict[str, Any]] = []
    unhashed_record_ids = sorted(
        str(other.get("run_id"))
        for other in records
        if other.get("run_id") != target.get("run_id")
        and other.get("document_id") != target.get("document_id")
        and not other.get("content_sha256")
    )
    hash_comparison_available = bool(target_hash) and not unhashed_record_ids
    comparison_limited = comparison_limited or not hash_comparison_available

    for other in records:
        if other.get("run_id") == target.get("run_id") or other.get("document_id") == target.get("document_id"):
            continue
        other_result = other.get("result") if isinstance(other.get("result"), dict) else {}
        other_keys = _value_keys(other_result)
        other_hash = other.get("content_sha256")
        exact_hash = bool(target_hash and other_hash and target_hash == other_hash)
        same_identity = bool(
            target_keys["vendor_name"]
            and target_keys["invoice_no"]
            and target_keys["vendor_name"] == other_keys["vendor_name"]
            and target_keys["invoice_no"] == other_keys["invoice_no"]
        )
        if not exact_hash and not same_identity:
            continue

        comparisons: dict[str, dict[str, str | None]] = {}
        reason_codes: list[str] = []
        if exact_hash:
            reason_codes.append("exact_content_hash")
        if same_identity:
            reason_codes.append("normalized_vendor_invoice_number_match")
        for name in ("invoice_date", "currency", "total"):
            current, previous = target_keys[name], other_keys[name]
            state = "unknown" if current is None or previous is None else ("match" if current == previous else "different")
            comparisons[name] = {"status": state, "current": current, "candidate": previous}
            reason_codes.append(f"{name}_{state}")
        candidates.append({
            "run_id": str(other.get("run_id")),
            "document_id": str(other.get("document_id")),
            "match_types": (["exact_content_hash"] if exact_hash else [])
            + (["normalized_invoice_identity"] if same_identity else []),
            "reason_codes": reason_codes,
            "comparisons": comparisons,
        })

    candidates.sort(key=lambda item: (item["run_id"], item["document_id"]))
    material = {
        "target": {"run_id": target.get("run_id"), "keys": target_keys, "content_sha256": target_hash},
        "candidates": candidates,
        "comparison_limited": comparison_limited,
        "unhashed_record_ids": unhashed_record_ids,
    }
    fingerprint = hashlib.sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    identity_ready = bool(target_keys["vendor_name"] and target_keys["invoice_no"])
    if candidates:
        state = "POTENTIAL_MATCH"
    elif not identity_ready and not target_hash:
        state = "INSUFFICIENT_DATA"
    elif comparison_limited:
        state = "COMPARISON_LIMITED"
    else:
        state = "NO_MATCH"
    return {
        "status": state,
        "candidates": candidates,
        "candidate_count": len(candidates),
        "analysis_fingerprint": fingerprint,
        "comparison_limited": comparison_limited,
        "hash_comparison_available": hash_comparison_available,
        "criteria": ["same_tenant_exact_content_sha256", "normalized_vendor_and_invoice_number"],
    }
