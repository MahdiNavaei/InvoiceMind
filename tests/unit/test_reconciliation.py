from decimal import Decimal
from types import SimpleNamespace

from app.services.reconciliation import mark_reconciliation_stale, reconcile_invoice, reconciliation_blockers


def ev(value, field):
    return [{"page": 1, "snippet": f"{field}: {value}"}]


def invoice(lines=None):
    lines = lines or [{"description": "Widget A", "quantity": "2", "unit_price": "10.00", "amount": "20.00"}]
    subtotal = sum((Decimal(line["amount"]) for line in lines), Decimal("0"))
    values = {"subtotal": str(subtotal), "tax": "0", "discount": "0", "total": str(subtotal)}
    evidence = {f"line_items.{i}.{field}": ev(value, field) for i, row in enumerate(lines) for field, value in row.items()}
    evidence.update({field: ev(value, field) for field, value in values.items()})
    return {"currency": "USD", "currency_unit": "USD", "line_items": lines, **values, "field_evidence": evidence}


def records(*, price="10.00", amount="50.00", received="2", receipt_po="PO-10", quantity="5"):
    po = SimpleNamespace(reference="PO-10", currency="USD", currency_unit="USD",
        lines=[SimpleNamespace(line_number=1, description="Widget A", quantity=quantity, unit_price=price, amount=amount)],
        model_dump=lambda **_: {"reference":"PO-10","currency":"USD","currency_unit":"USD","lines":[{"line_number":1,"description":"Widget A","quantity":quantity,"unit_price":price,"amount":amount}]})
    gr = SimpleNamespace(reference="GR-10", purchase_order_reference=receipt_po,
        lines=[SimpleNamespace(purchase_order_line_number=1, received_quantity=received)],
        model_dump=lambda **_: {"reference":"GR-10","purchase_order_reference":receipt_po,"lines":[{"purchase_order_line_number":1,"received_quantity":received}]})
    return po, gr


def test_full_three_way_match_is_exact_and_approval_eligible():
    po, gr = records()
    rec = reconcile_invoice(invoice(), po, gr)
    data = invoice()
    data["_reconciliation"] = rec
    assert rec["status"] == "FULL_MATCH"
    assert reconciliation_blockers(data) == []


def test_missing_receipt_and_missing_invoice_line_evidence_fail_closed():
    po, _ = records()
    data = invoice()
    rec = reconcile_invoice(data, po, None)
    data["_reconciliation"] = rec
    assert rec["status"] == "INSUFFICIENT_EVIDENCE"
    assert reconciliation_blockers(data)
    data = invoice()
    data["field_evidence"].pop("line_items.0.amount")
    po, gr = records()
    assert reconcile_invoice(data, po, gr)["status"] == "INSUFFICIENT_EVIDENCE"


def test_mismatch_and_partial_results_do_not_become_full_matches():
    po, gr = records(price="11.00", amount="55.00", received="1")
    assert reconcile_invoice(invoice(), po, gr)["status"] == "MISMATCH"
    lines = [
        {"description":"Widget A","quantity":"2","unit_price":"10","amount":"20"},
        {"description":"Widget B","quantity":"1","unit_price":"4","amount":"4"},
    ]
    po = SimpleNamespace(reference="PO-10",currency="USD",currency_unit="USD",lines=[
        SimpleNamespace(line_number=1,description="Widget A",quantity="5",unit_price="10",amount="50"),
        SimpleNamespace(line_number=2,description="Widget B",quantity="5",unit_price="5",amount="25")],
        model_dump=lambda **_: {"reference":"PO-10","currency":"USD","currency_unit":"USD","lines":[]})
    gr = SimpleNamespace(reference="GR-10",purchase_order_reference="PO-10",lines=[
        SimpleNamespace(purchase_order_line_number=1,received_quantity="2"),
        SimpleNamespace(purchase_order_line_number=2,received_quantity="1")],
        model_dump=lambda **_: {"reference":"GR-10","purchase_order_reference":"PO-10","lines":[]})
    assert reconcile_invoice(invoice(lines),po,gr)["status"] == "PARTIAL"


def test_currency_unit_and_receipt_reference_are_explicit():
    po, gr = records(receipt_po="OTHER")
    assert reconcile_invoice(invoice(),po,gr)["status"] == "MISMATCH"
    po, gr = records()
    data=invoice()
    data["currency_unit"]="toman"
    assert reconcile_invoice(data,po,gr)["status"] == "MISMATCH"


def test_changed_invoice_snapshot_invalidates_a_previously_full_reconciliation():
    po, gr = records()
    data = invoice()
    rec = reconcile_invoice(data, po, gr)
    data["_reconciliation"] = rec
    assert reconciliation_blockers(data) == []
    changed = mark_reconciliation_stale(data)
    assert changed["_reconciliation"]["current"] is False
    assert "purchase_order_reconciliation_stale_or_missing" in reconciliation_blockers(changed)



def test_repeated_invoice_description_cannot_reuse_one_order_and_receipt_allocation():
    rows = [
        {"description": "Widget A", "quantity": "2", "unit_price": "10.00", "amount": "20.00"},
        {"description": "Widget A", "quantity": "2", "unit_price": "10.00", "amount": "20.00"},
    ]
    po, gr = records(received="2")
    result = reconcile_invoice(invoice(rows), po, gr)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert all("repeated_invoice_description_ambiguous" in row["issues"] for row in result["lines"])


def test_unknown_receipt_line_reference_is_rejected():
    po, _ = records()
    gr = SimpleNamespace(reference="GR-10", purchase_order_reference="PO-10",
        lines=[SimpleNamespace(purchase_order_line_number=99, received_quantity="2")],
        model_dump=lambda **_: {"reference":"GR-10","purchase_order_reference":"PO-10","lines":[{"purchase_order_line_number":99,"received_quantity":"2"}]})
    result = reconcile_invoice(invoice(), po, gr)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["issues"] == ["goods_receipt_references_unknown_purchase_order_line"]


def test_nonpositive_quantities_negative_amounts_and_malformed_grouping_fail_closed():
    po, gr = records()
    bad = invoice()
    bad["line_items"][0]["quantity"] = "0"
    assert reconcile_invoice(bad, po, gr)["status"] == "INSUFFICIENT_EVIDENCE"
    bad = invoice()
    bad["line_items"][0]["unit_price"] = "-10"
    assert reconcile_invoice(bad, po, gr)["status"] == "INSUFFICIENT_EVIDENCE"
    bad = invoice()
    bad["line_items"][0]["amount"] = "1,23"
    assert reconcile_invoice(bad, po, gr)["status"] == "INSUFFICIENT_EVIDENCE"
    po, gr = records(received="-1")
    assert reconcile_invoice(invoice(), po, gr)["status"] == "INSUFFICIENT_EVIDENCE"


def test_reconciliation_input_schema_rejects_malformed_and_negative_financial_text():
    import pytest
    from pydantic import ValidationError
    from app.schemas import GoodsReceiptInput, PurchaseOrderInput

    with pytest.raises(ValidationError):
        PurchaseOrderInput.model_validate({
            "reference": "PO-10", "currency": "USD", "currency_unit": "USD",
            "lines": [{"line_number": 1, "description": "Widget A", "quantity": "2",
                       "unit_price": "1,23", "amount": "20"}],
        })
    with pytest.raises(ValidationError):
        PurchaseOrderInput.model_validate({
            "reference": "PO-10", "currency": "USD", "currency_unit": "USD",
            "lines": [{"line_number": 1, "description": "Widget A", "quantity": "0",
                       "unit_price": "-1", "amount": "0"}],
        })
    receipt = GoodsReceiptInput.model_validate({
        "reference": "GR-10", "purchase_order_reference": "PO-10",
        "lines": [{"purchase_order_line_number": 1, "received_quantity": "2"}],
    })
    assert receipt.lines[0].received_quantity == "2"


def test_receipt_quantity_above_purchase_order_is_a_mismatch():
    po, gr = records(received="6")
    result = reconcile_invoice(invoice(), po, gr)
    assert result["status"] == "MISMATCH"
    assert "received_quantity_exceeds_order" in result["issues"]


def test_line_subtotal_contradiction_blocks_match_and_consistent_evidenced_totals_pass():
    data = invoice()
    po, gr = records()
    data.update(subtotal="100", tax="25.50", discount="0", total="125.50")
    data["field_evidence"].update({k: ev(v,k) for k,v in (("subtotal","100"),("tax","25.50"),("discount","0"),("total","125.50"))})
    assert reconcile_invoice(data, po, gr)["status"] == "MISMATCH"
    data["line_items"][0].update(quantity="10", unit_price="10", amount="100")
    data["field_evidence"].update({f"line_items.0.{k}": ev(v,k) for k,v in data["line_items"][0].items()})
    po, gr = records(price="10", amount="100", received="10", quantity="10")
    assert reconcile_invoice(data, po, gr)["status"] == "FULL_MATCH"
    data["field_evidence"].pop("discount")
    assert reconcile_invoice(data, po, gr)["status"] == "INSUFFICIENT_EVIDENCE"


def test_reconciliation_document_evidence_rejects_malformed_or_extra_amount_tokens():
    po, gr = records()
    data = invoice()
    data["field_evidence"]["discount"] = [{"snippet": "Discount: 0.00 or 1.00 USD"}]
    assert reconcile_invoice(data, po, gr)["status"] == "INSUFFICIENT_EVIDENCE"
    data = invoice()
    data["field_evidence"]["discount"] = [{"snippet": "Discount: 0,00 USD"}]
    assert reconcile_invoice(data, po, gr)["status"] == "INSUFFICIENT_EVIDENCE"
