from __future__ import annotations

import json
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from app.config import settings
from app.services.document_sources import read_document_source
from services.model_router import select_model_for_extraction

ROOT = Path(__file__).resolve().parents[2]
REQUIRED_FIELDS = ("vendor_name", "invoice_no", "invoice_date", "total", "currency", "currency_unit")

_INVOICE2DATA_DISCOVERED = False
_INVOICE2DATA_EXTRACT: Callable[..., Any] | None = None
_INVOICE2DATA_LOAD_ERROR: str | None = None


@dataclass
class OCRResult:
    text: str
    provider: str
    confidence: float
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class StructuredExtractionResult:
    model_name: str
    route_name: str
    provider: str
    confidence: float
    result: dict[str, Any]
    details: dict[str, Any] = field(default_factory=dict)


def detect_language(filename: str) -> str:
    lower = filename.lower()
    if any(k in lower for k in ["fa", "farsi", "persian", "فارسی"]):
        return "fa"
    return "en"


def ocr_extract_text(file_path: str) -> str:
    return run_ocr(file_path).text


def run_ocr(file_path: str, filename: str | None = None) -> OCRResult:
    source = read_document_source(
        file_path,
        ocr_languages=settings.ocr_languages,
        ocr_timeout_seconds=settings.ocr_timeout_seconds,
        max_pdf_pages=settings.max_pdf_pages,
        max_image_pixels=settings.max_image_pixels,
    )
    return OCRResult(
        text=source["text"],
        provider=source["provider"],
        confidence=source["confidence"],
        details=source["details"],
    )


def extract_fields(
    text: str,
    filename: str,
    language: str,
    *,
    file_path: str | None = None,
    ocr_confidence: float = 0.75,
) -> tuple[str, dict[str, Any]]:
    out = run_structured_extraction(
        text=text,
        filename=filename,
        language=language,
        file_path=file_path,
        ocr_confidence=ocr_confidence,
    )
    return out.model_name, out.result


def run_structured_extraction(
    *,
    text: str,
    filename: str,
    language: str,
    file_path: str | None = None,
    ocr_confidence: float = 0.75,
    source_pages: list[dict[str, Any]] | None = None,
) -> StructuredExtractionResult:
    pages = source_pages or ([{"page": 1, "text": text, "width": None, "height": None, "words": []}] if text.strip() else [])
    detected_language = _detect_source_language(text)
    selected_model = select_model_for_extraction(
        {
            "language": detected_language,
            "pages": len(pages),
            "has_tables": _has_table_hints(text, filename),
            "quality": "high" if ocr_confidence >= settings.low_ocr_confidence_threshold else "low",
        }
    )

    raw_data: dict[str, Any] | None = None
    probe_details: dict[str, Any] = {"selected_model_not_invoked": selected_model}
    if file_path and settings.extraction_provider == "deterministic":
        raw_data, probe_details = _try_invoice2data_extract(file_path)

    if settings.extraction_provider in {"ollama", "openai_compatible"}:
        from app.services.local_inference import LocalInferenceError, invoke_local_invoice_model

        try:
            raw_result, provider_details = invoke_local_invoice_model(
                provider=settings.extraction_provider,
                base_url=settings.local_model_base_url,
                model=settings.local_model_name,
                pages=pages,
                timeout_seconds=settings.model_timeout_seconds,
                max_input_chars=settings.max_model_input_chars,
                max_response_bytes=settings.max_model_response_bytes,
            )
            result, evidence_issues = _validate_model_result(raw_result, pages)
        except LocalInferenceError as exc:
            raise ExtractionUnavailable(str(exc)) from exc
        provider = settings.extraction_provider
        route_name = "local_structured_inference"
        model_name = provider_details["model"]
        probe_details = {**provider_details, "evidence_issues": evidence_issues}
        confidence = 0.0
    else:
        if raw_data:
            result = _map_invoice2data_to_invoice_v1(raw_data, text=text, language=detected_language, filename=filename)
            provider = "invoice2data_template"
            probe_details["capability"] = "template_parser_not_live_model"
        else:
            result = _heuristic_extract(text=text, filename=filename, language=detected_language)
            provider = "deterministic_rules"
        route_name = "deterministic_rules_review"
        model_name = "not_invoked"
        confidence = 0.0

    result.setdefault("schema_version", "invoice_v1")
    result["evidence"] = [{"page": int(p.get("page", i + 1)), "snippet": str(p.get("text") or "")[:240]} for i, p in enumerate(pages)]
    if settings.extraction_provider not in {"ollama", "openai_compatible"}:
        result["field_evidence"] = _build_field_evidence(result, pages)
    result["extraction_meta"] = {
        "provider": provider,
        "ocr_confidence": round(float(ocr_confidence), 4),
        "extraction_confidence": round(float(confidence), 4),
        "selected_model": model_name,
        "invoice2data_probe": probe_details,
    }

    return StructuredExtractionResult(
        model_name=model_name,
        route_name=route_name,
        provider=provider,
        confidence=confidence,
        result=result,
        details=probe_details,
    )


class ExtractionUnavailable(RuntimeError):
    pass


def _detect_source_language(text: str) -> str:
    has_persian = bool(re.search(r"[\u0600-\u06ff]", text))
    has_latin = bool(re.search(r"[A-Za-z]", text))
    if has_persian and has_latin:
        return "mixed"
    if has_persian:
        return "fa"
    if has_latin:
        return "en"
    return "unknown"


def _validate_model_result(payload: dict[str, Any], pages: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    expected = {
        "vendor_name", "buyer_name", "invoice_no", "invoice_date", "invoice_date_calendar",
        "subtotal", "tax", "discount", "total", "currency", "currency_unit", "line_items", "field_evidence",
    }
    if set(payload) != expected:
        raise ExtractionUnavailable("model_schema_keys_invalid")
    for key in ("vendor_name", "buyer_name", "invoice_no", "invoice_date", "invoice_date_calendar", "currency", "currency_unit"):
        if payload[key] is not None and not isinstance(payload[key], str):
            raise ExtractionUnavailable(f"model_field_type_invalid:{key}")

    calendar = payload["invoice_date_calendar"]
    if calendar not in {None, "gregorian", "jalali"}:
        raise ExtractionUnavailable("model_date_calendar_invalid")
    invoice_date = payload["invoice_date"]
    if invoice_date is not None and not _validate_invoice_date(invoice_date, calendar):
        raise ExtractionUnavailable("model_invoice_date_invalid")

    result = {
        "schema_version": "invoice_v1",
        "vendor_name": _nonempty_or_none(payload["vendor_name"]),
        "buyer_name": _nonempty_or_none(payload["buyer_name"]),
        "invoice_no": _nonempty_or_none(payload["invoice_no"]),
        "invoice_date": invoice_date,
        "invoice_date_calendar": calendar,
        "currency": payload["currency"],
        "currency_unit": payload["currency_unit"],
        "line_items": [],
    }
    for key in ("subtotal", "tax", "discount", "total"):
        try:
            result[key] = _decimal_text(payload[key]) if payload[key] is not None else None
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ExtractionUnavailable(f"model_amount_invalid:{key}") from exc

    line_items = payload["line_items"]
    if not isinstance(line_items, list):
        raise ExtractionUnavailable("model_line_items_invalid")
    for item in line_items:
        if not isinstance(item, dict) or set(item) != {"description", "quantity", "unit_price", "amount"}:
            raise ExtractionUnavailable("model_line_item_schema_invalid")
        if not isinstance(item["description"], str):
            raise ExtractionUnavailable("model_line_item_description_invalid")
        normalized_item = {"description": item["description"].strip()}
        for key in ("quantity", "unit_price", "amount"):
            try:
                normalized_item[key] = _decimal_text(item[key]) if item[key] is not None else None
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise ExtractionUnavailable(f"model_line_item_value_invalid:{key}") from exc
        result["line_items"].append(normalized_item)

    evidence_rows = payload["field_evidence"]
    if not isinstance(evidence_rows, list):
        raise ExtractionUnavailable("model_evidence_invalid")
    evidence_map: dict[str, list[dict[str, Any]]] = {}
    for row in evidence_rows:
        if not isinstance(row, dict) or set(row) != {"field", "page", "quote", "start", "end"}:
            raise ExtractionUnavailable("model_evidence_row_invalid")
        field_name = row["field"]
        if not isinstance(field_name, str) or not isinstance(row["quote"], str):
            raise ExtractionUnavailable("model_evidence_row_invalid")
        evidence_map.setdefault(field_name, []).append({
            "page": row["page"],
            "quote": row["quote"],
            "region": {"kind": "text_span", "start": row["start"], "end": row["end"]},
        })
    evidence, evidence_issues = _verified_model_evidence(evidence_map, result, pages)
    result["field_evidence"] = evidence
    if result["currency"] not in {None, "USD", "EUR", "GBP", "IRR"}:
        raise ExtractionUnavailable("model_currency_unsupported")
    if result["currency_unit"] not in {None, "USD", "EUR", "GBP", "rial", "toman"}:
        raise ExtractionUnavailable("model_currency_unit_unsupported")
    return result, evidence_issues


def _verified_model_evidence(
    raw: Any,
    result: dict[str, Any],
    pages: list[dict[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    if not isinstance(raw, dict):
        raise ExtractionUnavailable("model_evidence_invalid")
    page_map = {int(page.get("page", i + 1)): str(page.get("text") or "") for i, page in enumerate(pages)}
    output: dict[str, list[dict[str, Any]]] = {}
    issues: list[str] = []
    known = {"vendor_name", "buyer_name", "invoice_no", "invoice_date", "currency", "currency_unit", "subtotal", "tax", "discount", "total"}
    for index, item in enumerate(result.get("line_items", [])):
        for field_name in ("description", "quantity", "unit_price", "amount"):
            known.add(f"line_items.{index}.{field_name}")
    for key, entries in raw.items():
        if key not in known or not isinstance(entries, list):
            issues.append(str(key))
            continue
        field_value: Any = result.get(key)
        if key.startswith("line_items."):
            _, index, name = key.split(".")
            field_value = result["line_items"][int(index)].get(name)
        valid: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            page_number, quote, region = entry.get("page"), entry.get("quote"), entry.get("region")
            if not isinstance(page_number, int) or page_number not in page_map or not isinstance(quote, str):
                continue
            source = page_map[page_number]
            if not quote.strip() or quote not in source or not _region_matches_quote(region, source, quote):
                continue
            if field_value is not None and not _value_appears_in_quote(field_value, quote):
                continue
            bbox = _bbox_for_span(next((page for page in pages if int(page.get("page", 1)) == page_number), {}), region["start"], region["end"])
            if bbox:
                region = {**region, "bbox": bbox}
            valid.append({"page": page_number, "snippet": quote, "region": region})
        output[key] = valid
        if field_value is not None and not valid:
            issues.append(key)
    for key in known:
        output.setdefault(key, [])
    return output, issues


def _region_matches_quote(region: Any, source: str, quote: str) -> bool:
    if not isinstance(region, dict) or region.get("kind") != "text_span":
        return False
    start, end = region.get("start"), region.get("end")
    return isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(source) and source[start:end] == quote


def _bbox_for_span(page: dict[str, Any], start: int, end: int) -> dict[str, int] | None:
    boxes = [
        word.get("bbox")
        for word in page.get("words", [])
        if isinstance(word, dict)
        and isinstance(word.get("start"), int)
        and isinstance(word.get("end"), int)
        and word["start"] < end
        and word["end"] > start
        and isinstance(word.get("bbox"), dict)
    ]
    if not boxes:
        return None
    left = min(int(box.get("x", 0)) for box in boxes)
    top = min(int(box.get("y", 0)) for box in boxes)
    right = max(int(box.get("x", 0)) + int(box.get("width", 0)) for box in boxes)
    bottom = max(int(box.get("y", 0)) + int(box.get("height", 0)) for box in boxes)
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def _value_appears_in_quote(value: Any, quote: str) -> bool:
    expected = str(value).strip()
    if expected.casefold() in quote.casefold():
        return True
    if isinstance(value, str):
        try:
            expected_decimal = Decimal(value)
        except InvalidOperation:
            return False
        for token in re.findall(r"[-+]?\d[\d,]*(?:\.\d+)?", _normalize_digits(quote)):
            try:
                if Decimal(token.replace(",", "")) == expected_decimal:
                    return True
            except InvalidOperation:
                continue
    return False


def _nonempty_or_none(value: str | None) -> str | None:
    return value.strip() if value and value.strip() else None


def _validate_invoice_date(value: str, calendar: str | None) -> bool:
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", value.strip())
    if not match or calendar is None:
        return False
    year, month, day = (int(part) for part in match.groups())
    if calendar == "gregorian":
        try:
            date(year, month, day)
            return year >= 1900
        except ValueError:
            return False
    return 1300 <= year <= 1499 and 1 <= month <= 12 and 1 <= day <= (31 if month <= 6 else 30 if month <= 11 else 30)


def _decimal_text(value: Any) -> str:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("money values must be decimal strings or integers")
    number = Decimal(str(value).replace(",", "").strip())
    if not number.is_finite():
        raise ValueError("money value must be finite")
    text_value = format(number, "f")
    if "." in text_value:
        text_value = text_value.rstrip("0").rstrip(".")
    return text_value or "0"


def required_field_coverage(result: dict[str, Any]) -> float:
    if not REQUIRED_FIELDS:
        return 1.0
    present = 0
    for key in REQUIRED_FIELDS:
        val = result.get(key)
        if val is not None and str(val).strip() != "":
            present += 1
    return present / len(REQUIRED_FIELDS)


def validate_result(
    result: dict[str, Any],
    *,
    extraction_confidence: float | None = None,
    ocr_confidence: float | None = None,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []

    missing = [f for f in REQUIRED_FIELDS if not str(result.get(f, "")).strip()]
    if missing:
        issues.append(
            {
                "code": "MISSING_REQUIRED_FIELDS",
                "severity": "error",
                "detail": f"Missing required fields: {', '.join(missing)}",
            }
        )

    subtotal = _to_decimal(result.get("subtotal"))
    tax = _to_decimal(result.get("tax"))
    total = _to_decimal(result.get("total"))
    if subtotal is not None and tax is not None and total is not None and subtotal + tax != total:
        issues.append(
            {
                "code": "TOTAL_MISMATCH",
                "severity": "warning",
                "detail": "subtotal + tax does not match total",
            }
        )

    if extraction_confidence is not None and extraction_confidence < settings.low_confidence_threshold:
        issues.append(
            {
                "code": "LOW_EXTRACTION_CONFIDENCE",
                "severity": "error",
                "detail": f"extraction confidence={extraction_confidence:.2f}",
            }
        )

    if ocr_confidence is not None and ocr_confidence < settings.low_ocr_confidence_threshold:
        issues.append(
            {
                "code": "LOW_OCR_CONFIDENCE",
                "severity": "error",
                "detail": f"ocr confidence={ocr_confidence:.2f}",
            }
        )

    return issues


def decide_final_status(
    result: dict[str, Any],
    issues: list[dict[str, Any]],
    *,
    extraction_confidence: float,
    ocr_confidence: float,
) -> tuple[str, list[str]]:
    reason_codes: list[str] = []
    coverage = required_field_coverage(result)

    if coverage < settings.required_field_coverage_threshold:
        reason_codes.append("LOW_REQUIRED_FIELD_COVERAGE")
    if extraction_confidence < settings.low_confidence_threshold:
        reason_codes.append("LOW_EXTRACTION_CONFIDENCE")
    if ocr_confidence < settings.low_ocr_confidence_threshold:
        reason_codes.append("LOW_OCR_CONFIDENCE")
    if any(i.get("severity") == "error" for i in issues):
        reason_codes.append("CRITICAL_VALIDATION_ISSUES")

    if reason_codes:
        return "NEEDS_REVIEW", reason_codes
    if issues:
        return "WARN", ["NON_CRITICAL_VALIDATION_ISSUES"]
    return "SUCCESS", []


def to_json_bytes(data: dict[str, Any]) -> bytes:
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def _extract_from_plain_text(path: Path) -> OCRResult | None:
    if not path.exists():
        return None
    if path.suffix.lower() not in {".txt", ".md", ".csv", ".json", ".log"}:
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="ignore").strip()
    except Exception:  # noqa: BLE001
        return None
    if not text:
        return None
    return OCRResult(text=text, provider="plain_text_reader", confidence=0.99)


def _extract_with_tesseract(path: Path) -> OCRResult | None:
    try:
        import pytesseract
        from PIL import Image
    except Exception:  # noqa: BLE001
        return None

    if not path.exists() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}:
        return None

    try:
        image = Image.open(path)
        text = pytesseract.image_to_string(image).strip()
        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        conf_values = []
        for val in data.get("conf", []):
            try:
                c = float(val)
            except Exception:  # noqa: BLE001
                continue
            if c >= 0:
                conf_values.append(c / 100.0)
        confidence = sum(conf_values) / len(conf_values) if conf_values else 0.0
    except Exception:  # noqa: BLE001
        return None

    if not text:
        return None
    return OCRResult(
        text=text,
        provider="tesseract",
        confidence=max(0.0, min(1.0, confidence)),
    )


def _deterministic_ocr_fallback(path: Path, filename: str) -> OCRResult:
    # No OCR provider is available. A filename or content hash is not document text.
    return OCRResult(
        text="",
        provider="unavailable",
        confidence=0.0,
        details={"reason": "no_ocr_engine_available"},
    )


def _try_invoice2data_extract(file_path: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    fn = _load_invoice2data_extract()
    details: dict[str, Any] = {"adapter": "invoice2data"}
    if not fn:
        details["status"] = "not_available"
        details["error"] = _INVOICE2DATA_LOAD_ERROR
        return None, details

    path = Path(file_path)
    if not path.exists():
        details["status"] = "input_missing"
        return None, details

    try:
        payload = fn(str(path))
    except TypeError:
        try:
            payload = fn(str(path), templates=None)
        except Exception as exc:  # noqa: BLE001
            details["status"] = "runtime_error"
            details["error"] = exc.__class__.__name__
            return None, details
    except Exception as exc:  # noqa: BLE001
        details["status"] = "runtime_error"
        details["error"] = exc.__class__.__name__
        return None, details

    if isinstance(payload, dict) and payload:
        details["status"] = "ok"
        return payload, details

    details["status"] = "empty_result"
    return None, details


def _load_invoice2data_extract() -> Callable[..., Any] | None:
    global _INVOICE2DATA_DISCOVERED
    global _INVOICE2DATA_EXTRACT
    global _INVOICE2DATA_LOAD_ERROR

    if _INVOICE2DATA_DISCOVERED:
        return _INVOICE2DATA_EXTRACT
    _INVOICE2DATA_DISCOVERED = True

    external_src = ROOT / "external" / "invoice2data" / "src"
    if external_src.exists():
        external_src_text = str(external_src)
        if external_src_text not in sys.path:
            sys.path.insert(0, external_src_text)

    try:
        from invoice2data import extract_data  # type: ignore
    except Exception as exc:  # noqa: BLE001
        _INVOICE2DATA_EXTRACT = None
        _INVOICE2DATA_LOAD_ERROR = exc.__class__.__name__
        return None

    _INVOICE2DATA_EXTRACT = extract_data
    _INVOICE2DATA_LOAD_ERROR = None
    return _INVOICE2DATA_EXTRACT


def _map_invoice2data_to_invoice_v1(
    raw: dict[str, Any],
    *,
    text: str,
    language: str,
    filename: str,
) -> dict[str, Any]:
    subtotal = _to_decimal(raw.get("amount_untaxed") if raw.get("amount_untaxed") is not None else raw.get("subtotal"))
    tax_value = raw.get("amount_tax")
    if tax_value is None:
        tax_value = raw.get("tax") if raw.get("tax") is not None else raw.get("vat")
    tax = _to_decimal(tax_value)
    total_value = raw.get("amount") if raw.get("amount") is not None else raw.get("total")
    total = _to_decimal(total_value)
    invoice_date, calendar = _extract_invoice_date(text)
    invoice_date = _normalize_date(raw.get("date")) or invoice_date
    if raw.get("date") is not None and invoice_date:
        calendar = "gregorian" if int(invoice_date[:4]) >= 1900 else "jalali"
    vendor = raw.get("issuer") or raw.get("seller") or raw.get("vendor")
    invoice_no = raw.get("invoice_number") or raw.get("invoice_no")
    currency = raw.get("currency")
    unit = raw.get("currency_unit")
    if currency is None or unit is None:
        detected_currency, detected_unit, _ = _detect_currency_info(text)
        currency = currency or detected_currency
        unit = unit or detected_unit
    return {
        "schema_version": "invoice_v1",
        "vendor_name": _nonempty_or_none(str(vendor)) if vendor is not None else None,
        "buyer_name": None,
        "invoice_no": _nonempty_or_none(str(invoice_no)) if invoice_no is not None else None,
        "invoice_date": invoice_date,
        "invoice_date_calendar": calendar,
        "subtotal": _decimal_text(subtotal) if subtotal is not None else None,
        "tax": _decimal_text(tax) if tax is not None else None,
        "discount": _decimal_text(_to_decimal(raw.get("discount"))) if raw.get("discount") is not None else None,
        "total": _decimal_text(total) if total is not None else None,
        "currency": str(currency).upper() if currency is not None else None,
        "currency_unit": str(unit).lower() if unit is not None else None,
        "line_items": [],
    }


def _heuristic_extract(*, text: str, filename: str, language: str) -> dict[str, Any]:
    vendor = _extract_vendor_from_text(text)
    invoice_no = _extract_invoice_no(text)
    invoice_date, date_calendar = _extract_invoice_date(text)
    subtotal = _extract_number_by_keywords(text, ("subtotal", "sub total", "جمع جزء"))
    tax = _extract_number_by_keywords(text, ("tax", "vat", "مالیات"))
    total = _extract_number_by_keywords(text, ("total", "amount due", "grand total", "جمع کل", "قابل پرداخت"))
    discount = _extract_number_by_keywords(text, ("discount", "تخفیف"))
    currency, currency_unit, currency_candidates = _detect_currency_info(text)
    line_items, line_item_parse_issues = _extract_line_items(text)
    return {
        "schema_version": "invoice_v1",
        "vendor_name": vendor,
        "buyer_name": None,
        "invoice_no": invoice_no,
        "invoice_date": invoice_date,
        "invoice_date_calendar": date_calendar,
        "subtotal": _decimal_text(subtotal) if subtotal is not None else None,
        "tax": _decimal_text(tax) if tax is not None else None,
        "discount": _decimal_text(discount) if discount is not None else None,
        "total": _decimal_text(total) if total is not None else None,
        "currency": currency,
        "currency_unit": currency_unit,
        "currency_candidates": currency_candidates,
        "line_items": line_items,
        "line_items_parse_issues": line_item_parse_issues,
    }


def _extract_line_items(text: str) -> tuple[list[dict[str, str]], list[str]]:
    """Parse only fully labelled source rows; leave ambiguous rows visible as blockers."""
    rows: list[dict[str, str]] = []
    issues: list[str] = []
    decimal_pattern = r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?"
    row_pattern = re.compile(
        rf"^\s*(?:line\s+)?item\s*:\s*(?P<description>[^|]{{1,300}}?)\s*"
        rf"\|\s*(?:quantity|qty)\s*:\s*(?P<quantity>{decimal_pattern})\s*"
        rf"\|\s*unit\s+price\s*:\s*(?P<unit_price>{decimal_pattern})\s*"
        rf"\|\s*amount\s*:\s*(?P<amount>{decimal_pattern})\s*$",
        re.IGNORECASE,
    )
    for source_line in _normalize_digits(text).splitlines():
        if not re.match(r"^\s*(?:(?:line\s+)?item)\s*:", source_line, re.IGNORECASE):
            continue
        match = row_pattern.fullmatch(source_line)
        if not match:
            issues.append("unsupported_or_ambiguous_invoice_line_format")
            continue
        row = {name: match.group(name).strip() for name in ("description", "quantity", "unit_price", "amount")}
        quantity, unit_price, amount = (_to_decimal(row[name]) for name in ("quantity", "unit_price", "amount"))
        if not row["description"] or quantity is None or unit_price is None or amount is None or quantity <= 0 or unit_price < 0 or amount < 0:
            issues.append("invalid_invoice_line_value")
            continue
        rows.append({**row, "quantity": _decimal_text(quantity), "unit_price": _decimal_text(unit_price), "amount": _decimal_text(amount)})
    return rows, sorted(set(issues))


def _extract_vendor_from_text(text: str) -> str | None:
    if not text:
        return None
    pattern = re.compile(
        r"^\s*(?:vendor|seller|supplier|from|فروشنده|صادرکننده)\s*[:：]\s*(.{3,120}?)\s*$",
        flags=re.IGNORECASE,
    )
    for line in text.splitlines():
        match = pattern.match(line)
        if match:
            return match.group(1).strip()
    return None


def _extract_invoice_no(text: str) -> str | None:
    if not text:
        return None
    patterns = [
        r"(?:invoice|inv)\s*(?:no|number|#)?\s*[:\-]?\s*([A-Za-z0-9\-_\/]+)",
        r"(?:شماره\s*فاکتور|شماره)\s*[:\-]?\s*([A-Za-z0-9\-_\/]+)",
    ]
    normalized = _normalize_digits(text)
    for pattern in patterns:
        m = re.search(pattern, normalized, flags=re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return None


def _extract_date_from_text(text: str) -> str | None:
    return _extract_invoice_date(text)[0]


def _extract_invoice_date(text: str) -> tuple[str | None, str | None]:
    if not text:
        return None, None
    normalized = _normalize_digits(text)
    candidates = re.findall(r"(?<!\d)(\d{4}[/-]\d{1,2}[/-]\d{1,2})(?!\d)", normalized)
    found: list[tuple[str, str]] = []
    for candidate in candidates:
        year, month, day = (int(value) for value in re.split(r"[/-]", candidate))
        calendar = "gregorian" if year >= 1900 else "jalali" if 1300 <= year <= 1499 else None
        if calendar and _validate_invoice_date(candidate, calendar):
            found.append((f"{year:04d}-{month:02d}-{day:02d}", calendar))
    return found[0] if found and all(item == found[0] for item in found) else (None, None)


def _normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    text = _normalize_digits(str(value)).strip()
    if not re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", text):
        return None
    return _extract_invoice_date(text)[0]


def _extract_number_by_keywords(text: str, keywords: tuple[str, ...]) -> Decimal | None:
    if not text:
        return None
    normalized = _normalize_digits(text)
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    number_pattern = re.compile(r"([-+]?\d[\d,]*(?:\.\d+)?)")
    values: list[Decimal] = []
    for line in lines:
        low = line.lower()
        if "total" in keywords and ("subtotal" in low or "sub total" in low):
            continue
        if not any(k in low for k in keywords):
            continue
        matches = number_pattern.findall(line)
        if matches:
            parsed = _to_decimal(matches[-1])
            if parsed is not None:
                values.append(parsed)
    return values[0] if values and all(value == values[0] for value in values) else None


def _has_table_hints(text: str, filename: str) -> bool:
    low_text = text.lower() if text else ""
    low_name = filename.lower()
    hints = ("qty", "quantity", "unit price", "line item", "item", "table", "rows")
    if any(k in low_name for k in ("table", "items", "lines")):
        return True
    return any(k in low_text for k in hints)


def _build_field_evidence(result: dict[str, Any], source_pages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    keys = ("invoice_no", "invoice_date", "invoice_date_calendar", "vendor_name", "buyer_name",
            "currency", "currency_unit", "total", "subtotal", "tax", "discount")
    evidence = {}
    for key in keys:
        value = result.get(key)
        if value is None:
            evidence[key] = []
        elif key in {"total", "subtotal", "tax", "discount"}:
            evidence[key] = _find_monetary_evidence(key, value, source_pages)
        else:
            evidence[key] = _find_value_evidence(value, source_pages)
    for index, line in enumerate(result.get("line_items") or []):
        row_evidence = _find_line_item_evidence(line, source_pages)
        for field_name in line:
            evidence[f"line_items.{index}.{field_name}"] = row_evidence.get(field_name, [])
    return evidence


_AMOUNT_LABELS = {
    "subtotal": {"subtotal", "sub total", "جمع جزء"},
    "tax": {"tax", "vat", "مالیات"},
    "discount": {"discount", "تخفیف"},
    "total": {"total", "grand total", "amount due", "جمع کل", "قابل پرداخت"},
}


def _find_monetary_evidence(field: str, value: Any, source_pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    expected = _to_decimal(value)
    labels = _AMOUNT_LABELS[field]
    matches = []
    pattern = re.compile(r"(?<![\w.,+-])[-+]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?(?![\w.,])")
    for page in source_pages:
        source = str(page.get("text") or "")
        for raw in source.splitlines():
            quote = raw.strip()
            if ":" not in quote and "：" not in quote:
                continue
            label, body = re.split(r"[:：]", quote, maxsplit=1)
            if " ".join(label.casefold().split()) not in labels:
                continue
            body = _normalize_digits(body)
            tokens = pattern.findall(body)
            parsed = [_to_decimal(token) for token in tokens]
            if expected is None or len(parsed) != 1 or parsed[0] is None or parsed[0] < 0 or parsed[0] != expected:
                return []
            start = source.find(quote)
            if start < 0:
                return []
            region = {"kind": "text_span", "start": start, "end": start + len(quote)}
            bbox = _bbox_for_span(page, start, start + len(quote))
            if bbox:
                region["bbox"] = bbox
            matches.append({"page": int(page.get("page", 1)), "snippet": quote, "region": region})
    return matches


def _find_line_item_evidence(line: dict[str, Any], source_pages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    for page in source_pages:
        source = str(page.get("text") or "")
        page_number = int(page.get("page", 1))
        for raw_quote in source.splitlines():
            quote = raw_quote.strip()
            parsed, issues = _extract_line_items(quote)
            if issues or parsed != [line]:
                continue
            start = source.find(quote)
            if start < 0:
                continue
            region = {"kind": "text_span", "start": start, "end": start + len(quote)}
            bbox = _bbox_for_span(page, start, start + len(quote))
            if bbox:
                region["bbox"] = bbox
            return {
                name: [{"page": page_number, "snippet": quote, "region": region}]
                for name in line
            }
    return {}


def _find_value_evidence(value: Any, source_pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    expected = str(value).strip()
    if not expected:
        return []
    for page in source_pages:
        source = str(page.get("text") or "")
        page_number = int(page.get("page", 1))
        for line in source.splitlines():
            quote = line.strip()
            if quote and _value_appears_in_quote(expected, quote):
                start = source.find(quote)
                if start >= 0:
                    end = start + len(quote)
                    region = {"kind": "text_span", "start": start, "end": end}
                    bbox = _bbox_for_span(page, start, end)
                    if bbox:
                        region["bbox"] = bbox
                    return [{"page": page_number, "snippet": quote, "region": region}]
    return []


def _value_appears_in_quote(value: Any, quote: str) -> bool:
    expected = str(value).strip()
    if expected.casefold() in quote.casefold():
        return True
    try:
        expected_decimal = Decimal(expected.replace(",", ""))
    except InvalidOperation:
        return False
    for token in re.findall(r"[-+]?\d[\d,]*(?:\.\d+)?", _normalize_digits(quote)):
        try:
            if Decimal(token.replace(",", "")) == expected_decimal:
                return True
        except InvalidOperation:
            continue
    return False




def _short_digest(data: bytes, *, length: int = 12) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()[:length]


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    text = _normalize_digits(str(value)).strip()
    if not text:
        return None
    text = re.sub(r"[^0-9,\.\-+]", "", text)
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind(".") and len(text.rsplit(",", 1)[1]) in {1, 2}:
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        tail = text.rsplit(",", 1)[1]
        text = text.replace(",", ".") if len(tail) in {1, 2} else text.replace(",", "")
    try:
        number = Decimal(text)
        return number if number.is_finite() else None
    except InvalidOperation:
        return None


def _to_number(value: Any) -> float | None:
    number = _to_decimal(value)
    return float(number) if number is not None else None


def _decimal_text(value: Any) -> str:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("money values must be decimal strings or integers")
    number = value if isinstance(value, Decimal) else _to_decimal(value)
    if number is None or not number.is_finite():
        raise ValueError("money value is not a finite decimal")
    text_value = format(number, "f")
    if "." in text_value:
        text_value = text_value.rstrip("0").rstrip(".")
    return text_value or "0"


def _detect_currency_info(text: str) -> tuple[str | None, str | None, list[str]]:
    if not text:
        return None, None, []
    normalized = _normalize_digits(text).upper()
    candidates: set[tuple[str, str]] = set()
    for code in re.findall(r"(?<![A-Z])(?:USD|EUR|GBP|IRR)(?![A-Z])", normalized):
        candidates.add((code, code))
    lowered = text.casefold()
    if re.search(r"ریال|\brials?\b", lowered):
        candidates.add(("IRR", "rial"))
    if re.search(r"تومان|\btomans?\b", lowered):
        candidates.add(("IRR", "toman"))
    values = sorted({f"{currency}:{unit}" for currency, unit in candidates})
    if len(candidates) != 1:
        return None, None, values
    currency, unit = next(iter(candidates))
    if unit == currency and currency == "IRR":
        unit = "rial"
    return currency, unit, values




def _normalize_digits(text: str) -> str:
    if not text:
        return text
    translation = str.maketrans(
        {
            "۰": "0",
            "۱": "1",
            "۲": "2",
            "۳": "3",
            "۴": "4",
            "۵": "5",
            "۶": "6",
            "۷": "7",
            "۸": "8",
            "۹": "9",
            "٠": "0",
            "١": "1",
            "٢": "2",
            "٣": "3",
            "٤": "4",
            "٥": "5",
            "٦": "6",
            "٧": "7",
            "٨": "8",
            "٩": "9",
            "٬": ",",
            "،": ",",
        }
    )
    return text.translate(translation)
