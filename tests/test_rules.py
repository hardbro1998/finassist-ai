from datetime import date
from decimal import Decimal

from app.chunking import chunk_policy
from app.rules import check_invoice

VENDORS = {
    "V001": {"name": "ABC Supplies", "bank_account": "5010001", "approved": True},
    "V008": {"name": "Vega Logistics", "bank_account": "5010008", "approved": False},
}
POS = {
    "PO-88": {"vendor_id": "V001", "amount": Decimal("50000.00")},
}


def make_invoice(**overrides):
    base = {
        "invoice_number": "INV-1",
        "vendor_id": "V001",
        "vendor_name": "ABC Supplies",
        "po_number": "PO-88",
        "invoice_date": date(2026, 9, 24),
        "subtotal": Decimal("50000.00"),
        "tax": Decimal("9000.00"),
        "total": Decimal("59000.00"),
        "bank_account": "5010001",
    }
    base.update(overrides)
    return base


def codes(flags):
    return [f.rule_code for f in flags]


def test_clean_invoice_has_no_flags():
    inv = make_invoice(total=Decimal("20000.00"), subtotal=Decimal("20000.00"), tax=Decimal("0"))
    assert check_invoice(inv, POS, VENDORS, []) == []


def test_guide_example_is_over_po_by_9000_and_18_percent():
    flags = check_invoice(make_invoice(), POS, VENDORS, [])
    assert codes(flags) == ["OVER_PO"]
    assert "INR 9000.00" in flags[0].detail
    assert "(18%)" in flags[0].detail


def test_over_po_counts_earlier_invoices_on_same_po():
    earlier = [{"invoice_number": "INV-0", "vendor_id": "V001", "po_number": "PO-88",
                "total": Decimal("40000.00"), "invoice_date": date(2026, 9, 1)}]
    inv = make_invoice(total=Decimal("12000.00"), subtotal=Decimal("12000.00"), tax=Decimal("0"))
    assert codes(check_invoice(inv, POS, VENDORS, earlier)) == ["OVER_PO"]


def test_within_five_percent_tolerance_is_not_flagged():
    inv = make_invoice(total=Decimal("52500.00"), subtotal=Decimal("52500.00"), tax=Decimal("0"))
    assert "OVER_PO" not in codes(check_invoice(inv, POS, VENDORS, []))


def test_missing_po():
    flags = check_invoice(make_invoice(po_number=None), POS, VENDORS, [])
    assert "MISSING_PO" in codes(flags)


def test_unknown_vendor_when_not_in_master():
    inv = make_invoice(vendor_id=None, vendor_name="Rapid Gadgets LLP",
                       total=Decimal("20000.00"), subtotal=Decimal("20000.00"), tax=Decimal("0"))
    assert codes(check_invoice(inv, POS, VENDORS, [])) == ["UNKNOWN_VENDOR"]


def test_vendor_marked_not_approved_is_flagged():
    flags = check_invoice(make_invoice(vendor_id="V008", vendor_name="Vega Logistics"), POS, VENDORS, [])
    assert "UNKNOWN_VENDOR" in codes(flags)


def test_duplicate_by_invoice_number():
    prior = [{"invoice_number": "INV-1", "vendor_id": "V001", "po_number": None,
              "total": Decimal("1.00"), "invoice_date": date(2026, 1, 1)}]
    flags = check_invoice(make_invoice(total=Decimal("1.00"), subtotal=Decimal("1.00"), tax=Decimal("0")),
                          POS, VENDORS, prior)
    assert "DUPLICATE" in codes(flags)


def test_duplicate_by_vendor_amount_and_date():
    prior = [{"invoice_number": "OTHER", "vendor_id": "V001", "po_number": None,
              "total": Decimal("59000.00"), "invoice_date": date(2026, 9, 24)}]
    assert "DUPLICATE" in codes(check_invoice(make_invoice(), POS, VENDORS, prior))


def test_bank_change_is_flagged():
    flags = check_invoice(make_invoice(bank_account="6200998877"), POS, VENDORS, [])
    assert "BANK_CHANGE" in codes(flags)


def test_math_error_is_flagged_above_one_rupee():
    flags = check_invoice(make_invoice(total=Decimal("59500.00")), POS, VENDORS, [])
    assert "MATH_ERROR" in codes(flags)


def test_one_rupee_difference_is_tolerated():
    flags = check_invoice(make_invoice(subtotal=Decimal("50000.00"), tax=Decimal("9000.00"),
                                       total=Decimal("59001.00")), POS, VENDORS, [])
    assert "MATH_ERROR" not in codes(flags)


def test_policy_chunks_keep_section_numbers():
    text = "# Title\n\n## 1. First\n\nSome text.\n\n## 2. Second\n\nMore text."
    chunks = chunk_policy(text)
    assert [(c.section, c.title) for c in chunks] == [("1", "First"), ("2", "Second")]


def test_long_section_is_split_under_limit():
    body = "\n\n".join(["Sentence number %d about invoices." % i for i in range(200)])
    chunks = chunk_policy(f"## 3. Long\n\n{body}", max_chars=800, overlap=100)
    assert len(chunks) > 1
    assert all(len(c.text) <= 800 for c in chunks)
    assert all(c.section == "3" for c in chunks)
