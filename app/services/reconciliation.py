from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any

_NUM = re.compile(r"(?<![\w])[-+]?\d[\d,]*(?:\.\d+)?(?![\w])")


def _decimal(value: Any) -> Decimal | None:
    if not isinstance(value, str) or len(value) > 48:
        return None
    text = value.strip()
    # Accept plain decimals or correctly grouped thousands only. Never repair
    # malformed punctuation such as 1,23 into a plausible financial value.
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        return None
    text = text.replace(",", "")
    try:
        result = Decimal(text)
    except InvalidOperation:
        return None
    if not result.is_finite() or len(result.as_tuple().digits) > 28 or abs(result.as_tuple().exponent) > 12 or abs(result.adjusted()) > 18:
        return None
    return result


def _key(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    return normalized or None


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _snapshot(invoice: dict) -> dict:
    return {
        "line_items": invoice.get("line_items"),
        "line_items_parse_issues": invoice.get("line_items_parse_issues"),
        "currency": invoice.get("currency"),
        "currency_unit": invoice.get("currency_unit"),
        "subtotal": invoice.get("subtotal"), "tax": invoice.get("tax"),
        "discount": invoice.get("discount"), "total": invoice.get("total"),
        "field_evidence": invoice.get("field_evidence"),
    }


def _evidenced(invoice: dict, index: int, field: str, value: Any) -> bool:
    rows = invoice.get("field_evidence")
    entries = rows.get(f"line_items.{index}.{field}") if isinstance(rows, dict) else None
    if not isinstance(entries, list) or value is None:
        return False
    expected_text = _key(value) if field == "description" else None
    expected_number = _decimal(str(value)) if field != "description" else None
    for row in entries:
        if not isinstance(row, dict):
            continue
        quote = row.get("snippet", row.get("quote"))
        if not isinstance(quote, str):
            continue
        if expected_text and expected_text in (_key(quote) or ""):
            return True
        if expected_number is not None and any(_decimal(token) == expected_number for token in _NUM.findall(quote)):
            return True
    return False


_MONEY_LABELS = {
    "subtotal": {"subtotal", "sub total", "جمع جزء"},
    "tax": {"tax", "vat", "مالیات"},
    "discount": {"discount", "تخفیف"},
    "total": {"total", "grand total", "amount due", "جمع کل", "قابل پرداخت"},
}


def _field_evidenced(invoice: dict, field: str, value: Any) -> bool:
    rows = invoice.get("field_evidence")
    entries = rows.get(field) if isinstance(rows, dict) else None
    expected = _decimal(str(value)) if value is not None else None
    labels = _MONEY_LABELS.get(field)
    if expected is None or not isinstance(entries, list) or not labels:
        return False
    found = []
    for row in entries:
        quote = row.get("snippet", row.get("quote")) if isinstance(row, dict) else None
        if not isinstance(quote, str) or ":" not in quote and "：" not in quote:
            return False
        label, body = re.split(r"[:：]", quote, maxsplit=1)
        body = "".join(str(unicodedata.digit(ch)) if ch.isdecimal() else ch for ch in body).replace("٬", ",").replace("٫", ".")
        if " ".join(label.casefold().split()) not in labels:
            return False
        tokens = [_decimal(token) for token in _NUM.findall(body)]
        tokens = [token for token in tokens if token is not None]
        if len(tokens) != 1 or tokens[0] != expected:
            return False
        found.append(tokens[0])
    return bool(found)


def reconciliation_blockers(invoice: dict) -> list[str]:
    reconciliation = invoice.get("_reconciliation")
    if not isinstance(reconciliation, dict) or reconciliation.get("required") is not True:
        return []
    blockers = []
    if reconciliation.get("status") != "FULL_MATCH":
        blockers.append("purchase_order_goods_receipt_not_fully_matched")
    records = reconciliation.get("records")
    if reconciliation.get("current") is not True or not isinstance(records, dict):
        blockers.append("purchase_order_reconciliation_stale_or_missing")
    elif reconciliation.get("invoice_snapshot_sha256") != _hash(_snapshot(invoice)):
        blockers.append("purchase_order_reconciliation_stale_or_missing")
    elif reconciliation.get("input_sha256") != _hash(records):
        blockers.append("purchase_order_reconciliation_input_changed")
    return blockers


def reconcile_invoice(invoice: dict, po: Any, receipt: Any) -> dict:
    records = {
        "purchase_order": po.model_dump(mode="json") if po is not None else None,
        "goods_receipt": receipt.model_dump(mode="json") if receipt is not None else None,
    }
    result = {
        "schema_version": "po_gr_v1", "required": True, "status": "INSUFFICIENT_EVIDENCE", "current": True,
        "purchase_order_reference": getattr(po, "reference", None), "goods_receipt_reference": getattr(receipt, "reference", None),
        "source": "reviewer_provided_structured_records", "records": records,
        "input_sha256": _hash(records), "invoice_snapshot_sha256": _hash(_snapshot(invoice)), "lines": [], "issues": [],
    }
    invoice_lines = invoice.get("line_items")
    if po is None or receipt is None:
        result["issues"] = ["purchase_order_or_goods_receipt_missing"]
        return result
    if not isinstance(invoice_lines, list) or not invoice_lines:
        result["issues"] = ["invoice_line_items_missing"]
        return result
    if any(not isinstance(line, dict) for line in invoice_lines):
        result["issues"] = ["invoice_line_item_shape_invalid"]
        return result
    if invoice.get("line_items_parse_issues"):
        result["issues"] = ["invoice_line_items_parse_incomplete"]
        return result
    monetary = {}
    for field in ("subtotal", "tax", "discount", "total"):
        value = invoice.get(field)
        amount = _decimal(str(value)) if value is not None else None
        if amount is None or amount < 0 or not _field_evidenced(invoice, field, value):
            result["issues"] = ["invoice_document_amount_evidence_missing_or_invalid"]
            return result
        monetary[field] = amount
    with localcontext() as ctx:
        ctx.prec = 80
        if monetary["total"] != monetary["subtotal"] - monetary["discount"] + monetary["tax"]:
            result["status"], result["issues"] = "MISMATCH", ["invoice_document_amount_arithmetic_mismatch"]
            return result
        return result
    if receipt.purchase_order_reference != po.reference:
        result["status"], result["issues"] = "MISMATCH", ["purchase_order_reference_mismatch"]
        return result
    if po.currency not in {"USD", "EUR", "GBP", "IRR"}:
        result["status"], result["issues"] = "MISMATCH", ["unsupported_currency"]
        return result
    valid_unit = po.currency_unit in ({"rial", "toman"} if po.currency == "IRR" else {po.currency})
    if not valid_unit or invoice.get("currency") != po.currency or invoice.get("currency_unit") != po.currency_unit:
        result["status"], result["issues"] = "MISMATCH", ["invoice_purchase_order_currency_or_unit_mismatch"]
        return result
    descriptions = [_key(line.description) for line in po.lines]
    po_numbers = [line.line_number for line in po.lines]
    if None in descriptions or len(set(descriptions)) != len(descriptions) or len(set(po_numbers)) != len(po_numbers):
        result["issues"] = ["purchase_order_line_identity_ambiguous"]
        return result
    po_line_numbers = set(po_numbers)
    received = {}
    for line in receipt.lines:
        if line.purchase_order_line_number not in po_line_numbers:
            result["issues"] = ["goods_receipt_references_unknown_purchase_order_line"]
            return result
        if line.purchase_order_line_number in received:
            result["issues"] = ["duplicate_goods_receipt_line_number"]
            return result
        received[line.purchase_order_line_number] = _decimal(line.received_quantity)
        if received[line.purchase_order_line_number] is None or received[line.purchase_order_line_number] < 0:
            result["issues"] = ["goods_receipt_quantity_invalid"]
            return result
    full = 0
    line_amounts: list[Decimal] = []
    insufficient = False
    invoice_descriptions = [_key(line.get("description")) for line in invoice_lines if isinstance(line, dict)]
    description_counts = {description: invoice_descriptions.count(description) for description in set(invoice_descriptions) if description}
    with localcontext() as ctx:
        ctx.prec = 80
        for idx, item in enumerate(invoice_lines):
            desc = _key(item.get("description"))
            candidates = [line for line in po.lines if _key(line.description) == desc] if desc else []
            out = {"invoice_line": idx + 1, "status": "INSUFFICIENT_EVIDENCE", "issues": []}
            if desc and description_counts.get(desc, 0) > 1:
                out["issues"] = ["repeated_invoice_description_ambiguous"]
                insufficient = True
                result["lines"].append(out)
                continue
            if len(candidates) != 1:
                out["issues"] = ["invoice_line_identity_missing_or_unmatched"]
                insufficient = True
                result["lines"].append(out)
                continue
            match = candidates[0]
            out["purchase_order_line"] = match.line_number
            fields = ("description", "quantity", "unit_price", "amount")
            if any(item.get(name) is None or not _evidenced(invoice, idx, name, item.get(name)) for name in fields):
                out["issues"] = ["invoice_line_source_evidence_missing"]
                insufficient = True
                result["lines"].append(out)
                continue
            iq, ip, ia = (_decimal(str(item.get(name))) for name in ("quantity", "unit_price", "amount"))
            oq, op, oa = (_decimal(match.quantity), _decimal(match.unit_price), _decimal(match.amount))
            rq = received.get(match.line_number)
            if any(x is None for x in (iq, ip, ia, oq, op, oa, rq)):
                out["issues"] = ["line_quantity_or_amount_missing_or_out_of_bounds"]
                insufficient = True
                result["lines"].append(out)
                continue
            if iq <= 0 or oq <= 0:
                out["issues"] = ["line_quantity_must_be_positive"]
                insufficient = True
                result["lines"].append(out)
                continue
            if any(x < 0 for x in (ip, ia, op, oa, rq)):
                out["issues"] = ["negative_line_amount_or_receipt_quantity"]
                insufficient = True
                result["lines"].append(out)
                continue
            issues = []
            if oq * op != oa:
                issues.append("purchase_order_line_arithmetic_mismatch")
            if iq > oq:
                issues.append("invoice_quantity_exceeds_order")
            if ip != op or ia != iq * op:
                issues.append("invoice_price_or_amount_differs_from_order")
            line_amounts.append(ia)
            if rq < iq:
                issues.append("received_quantity_below_invoice_quantity")
            if rq > oq:
                issues.append("received_quantity_exceeds_order")
            if issues:
                out["status"], out["issues"] = "MISMATCH", issues
            else:
                out["status"], out["received_quantity"] = "MATCH", format(rq, "f")
                full += 1
            result["lines"].append(out)
    if insufficient:
        result["status"] = "INSUFFICIENT_EVIDENCE"
    else:
        with localcontext() as ctx:
            ctx.prec = 80
            line_subtotal = sum(line_amounts, Decimal("0"))
        if full == len(invoice_lines) and line_subtotal == monetary["subtotal"]:
            result["status"] = "FULL_MATCH"
        elif full == len(invoice_lines):
            result["status"], result["issues"] = "MISMATCH", ["invoice_line_subtotal_mismatch"]
        elif full:
            result["status"] = "PARTIAL"
        else:
            result["status"] = "MISMATCH"
    result["issues"] = sorted(set(result["issues"]) | {issue for row in result["lines"] for issue in row["issues"]})
    return result


def mark_reconciliation_stale(invoice: dict) -> dict:
    updated = json.loads(json.dumps(invoice, ensure_ascii=False))
    rec = updated.get("_reconciliation")
    if isinstance(rec, dict) and rec.get("required") is True:
        rec["current"] = False
        rec["stale_reason"] = "invoice_revision_changed"
    return updated
