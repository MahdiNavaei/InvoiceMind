from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from app.config import settings
from services.model_router import select_model_for_extraction

ROOT = Path(__file__).resolve().parents[2]
REQUIRED_FIELDS = ("vendor_name", "invoice_no", "invoice_date", "total", "currency")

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
    path = Path(file_path)
    effective_name = filename or path.name

    text_file = _extract_from_plain_text(path)
    if text_file:
        return text_file

    tesseract_result = _extract_with_tesseract(path)
    if tesseract_result:
        return tesseract_result

    return _deterministic_ocr_fallback(path, effective_name)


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
) -> StructuredExtractionResult:
    selected_model = select_model_for_extraction(
        {
            "language": language,
            "pages": 1,
            "has_tables": _has_table_hints(text, filename),
            "quality": "high" if ocr_confidence >= settings.low_ocr_confidence_threshold else "low",
        }
    )

    raw_data: dict[str, Any] | None = None
    probe_details: dict[str, Any] = {"selected_model_not_invoked": selected_model}
    if file_path:
        raw_data, probe_details = _try_invoice2data_extract(file_path)

    if raw_data:
        result = _map_invoice2data_to_invoice_v1(raw_data, text=text, language=language, filename=filename)
        provider = "invoice2data_template"
        route_name = "deterministic_rules_review"
        probe_details["capability"] = "template_parser_not_live_model"
    else:
        result = _heuristic_extract(text=text, filename=filename, language=language)
        provider = "deterministic_rules"
        route_name = "deterministic_rules_review"

    # No calibrated inference provider is wired into this path. Keep confidence at
    # zero so a selected model route or a populated template can never imply one ran.
    confidence = 0.0
    result.setdefault("schema_version", "invoice_v1")
    result["evidence"] = [{"page": 1, "snippet": text[:240]}] if text.strip() else []
    result["field_evidence"] = _build_field_evidence(result, text)
    result["extraction_meta"] = {
        "provider": provider,
        "ocr_confidence": round(float(ocr_confidence), 4),
        "extraction_confidence": round(float(confidence), 4),
        "invoice2data_probe": probe_details,
    }

    return StructuredExtractionResult(
        model_name="not_invoked",
        route_name=route_name,
        provider=provider,
        confidence=confidence,
        result=result,
        details=probe_details,
    )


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

    subtotal = _to_number(result.get("subtotal")) or 0.0
    tax = _to_number(result.get("tax")) or 0.0
    total = _to_number(result.get("total")) or 0.0
    if round(subtotal + tax, 2) != round(total, 2):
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
    subtotal = _to_number(raw.get("amount_untaxed") if raw.get("amount_untaxed") is not None else raw.get("subtotal"))
    tax = _to_number(raw.get("amount_tax") if raw.get("amount_tax") is not None else raw.get("tax") if raw.get("tax") is not None else raw.get("vat"))
    total = _to_number(raw.get("amount") if raw.get("amount") is not None else raw.get("total"))

    # Do not backfill absent invoice facts from arithmetic, today's date, filename,
    # language, or a generic vendor label. Missing source values stay null.
    invoice_date = _normalize_date(raw.get("date")) or _extract_date_from_text(text)
    invoice_no = raw.get("invoice_number") or raw.get("invoice_no")
    vendor_name = raw.get("issuer") or raw.get("seller") or raw.get("vendor")
    currency = raw.get("currency")

    return {
        "schema_version": "invoice_v1",
        "vendor_name": str(vendor_name).strip() if vendor_name is not None and str(vendor_name).strip() else None,
        "invoice_no": str(invoice_no).strip() if invoice_no is not None and str(invoice_no).strip() else None,
        "invoice_date": invoice_date,
        "subtotal": round(float(subtotal), 2) if subtotal is not None else None,
        "tax": round(float(tax), 2) if tax is not None else None,
        "total": round(float(total), 2) if total is not None else None,
        "currency": str(currency).strip().upper() if currency is not None and str(currency).strip() else None,
        "evidence": [{"page": 1, "snippet": text[:240]}] if text.strip() else [],
    }


def _heuristic_extract(*, text: str, filename: str, language: str) -> dict[str, Any]:
    vendor = _extract_vendor_from_text(text)
    invoice_no = _extract_invoice_no(text)
    invoice_date = _extract_date_from_text(text)

    subtotal = _extract_number_by_keywords(text, ("subtotal", "sub total", "جمع جزء"))
    tax = _extract_number_by_keywords(text, ("tax", "vat", "مالیات"))
    total = _extract_number_by_keywords(text, ("total", "amount due", "grand total", "جمع کل", "قابل پرداخت"))
    currency = _extract_currency_from_text(text)

    return {
        "schema_version": "invoice_v1",
        "vendor_name": vendor,
        "invoice_no": invoice_no,
        "invoice_date": invoice_date,
        "subtotal": round(float(subtotal), 2) if subtotal is not None else None,
        "tax": round(float(tax), 2) if tax is not None else None,
        "total": round(float(total), 2) if total is not None else None,
        "currency": currency,
        "evidence": [{"page": 1, "snippet": text[:240]}] if text.strip() else [],
    }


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
    if not text:
        return None
    normalized = _normalize_digits(text)
    candidates = re.findall(r"(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2}|\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})", normalized)
    for candidate in candidates:
        normalized_date = _normalize_date(candidate)
        if normalized_date:
            return normalized_date
    return None


def _extract_number_by_keywords(text: str, keywords: tuple[str, ...]) -> float | None:
    if not text:
        return None
    normalized = _normalize_digits(text)
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    number_pattern = re.compile(r"([-+]?\d[\d,]*(?:\.\d+)?)")

    for line in lines:
        low = line.lower()
        if "total" in keywords and ("subtotal" in low or "sub total" in low):
            continue
        if not any(k in low for k in keywords):
            continue
        matches = number_pattern.findall(line)
        if not matches:
            continue
        parsed = _to_number(matches[-1])
        if parsed is not None:
            return parsed
    return None


def _has_table_hints(text: str, filename: str) -> bool:
    low_text = text.lower() if text else ""
    low_name = filename.lower()
    hints = ("qty", "quantity", "unit price", "line item", "item", "table", "rows")
    if any(k in low_name for k in ("table", "items", "lines")):
        return True
    return any(k in low_text for k in hints)


def _build_field_evidence(result: dict[str, Any], text: str) -> dict[str, list[dict[str, Any]]]:
    # A generic page excerpt is not field evidence. Attach a field only when its
    # extracted value is directly present in a source line.
    out: dict[str, list[dict[str, Any]]] = {}
    for key in ("invoice_no", "invoice_date", "vendor_name", "currency", "total", "subtotal", "tax"):
        value = result.get(key)
        quote = _find_value_quote(text, value)
        out[key] = [{"page": 1, "snippet": quote}] if quote else []
    return out


def _find_value_quote(text: str, value: Any) -> str | None:
    if value is None or not text.strip():
        return None
    value_text = str(value).strip()
    if not value_text:
        return None
    for line in text.splitlines():
        candidate = line.strip()
        if value_text.casefold() in candidate.casefold():
            return candidate[:300]
        # Parsed numeric values may have had separators normalized. Verify a
        # numeric token on the line instead of treating the whole page as proof.
        if isinstance(value, (int, float)):
            parsed_values = [_to_number(token) for token in re.findall(r"[-+]?\d[\d,]*(?:\.\d+)?", _normalize_digits(candidate))]
            if any(parsed is not None and abs(parsed - float(value)) < 0.000001 for parsed in parsed_values):
                return candidate[:300]
    return None


def _extract_currency_from_text(text: str) -> str | None:
    if not text:
        return None
    normalized = _normalize_digits(text).upper()
    # Currency is explicit only when the source states a code. Toman and rial
    # are intentionally not inferred from language or silently conflated here.
    match = re.search(r"(?<![A-Z])(?:USD|EUR|GBP|CAD|AUD|IRR|IRT)(?![A-Z])", normalized)
    return match.group(0) if match else None


def _short_digest(data: bytes, *, length: int = 12) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()[:length]


def _to_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)

    text = _normalize_digits(str(value)).strip()
    if not text:
        return None
    text = re.sub(r"[^0-9,\.\-]", "", text)
    if text.count(",") > 0 and text.count(".") == 0:
        text = text.replace(",", "")
    elif text.count(",") > 0 and text.count(".") > 0:
        text = text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    text = _normalize_digits(str(value)).strip()
    if not text:
        return None
    text = text.replace("/", "-")

    parts = text.split("-")
    if len(parts) != 3:
        return None
    try:
        p0 = int(parts[0])
        p1 = int(parts[1])
        p2 = int(parts[2])
    except ValueError:
        return None

    if p0 > 1900:
        y, m, d = p0, p1, p2
    else:
        d, m, y = p0, p1, p2
        if y < 100:
            y = 2000 + y
    if m < 1 or m > 12 or d < 1 or d > 31:
        return None
    return f"{y:04d}-{m:02d}-{d:02d}"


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
