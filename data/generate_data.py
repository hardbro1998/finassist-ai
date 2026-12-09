"""Generate synthetic vendors, purchase orders and invoice PDFs with planted errors.

Run on your personal laptop, not on the organisation machine:
    python -m data.generate_data

Outputs:
    data/seed/vendors.json
    data/seed/purchase_orders.json
    data/seed/invoices.json        (ground-truth field values, in order)
    data/seed/answer_key.json      (expected rule codes per invoice)
    data/invoices/*.pdf            (text-based PDF invoices)
"""

import json
import random
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent
SEED_DIR = ROOT / "seed"
PDF_DIR = ROOT / "invoices"

random.seed(42)

VENDORS = [
    {"vendor_id": "V001", "name": "ABC Supplies", "gstin": "29ABCSU1234A1Z1", "approved": True},
    {"vendor_id": "V002", "name": "Sri Ganesh Stationers", "gstin": "33SGSTA2345B1Z2", "approved": True},
    {"vendor_id": "V003", "name": "Metro Print Works", "gstin": "27MPWRK3456C1Z3", "approved": True},
    {"vendor_id": "V004", "name": "Nilgiri Electricals", "gstin": "33NGELC4567D1Z4", "approved": True},
    {"vendor_id": "V005", "name": "Kaveri IT Services", "gstin": "29KVRIT5678E1Z5", "approved": True},
    {"vendor_id": "V006", "name": "Deccan Packaging Co", "gstin": "36DCPKG6789F1Z6", "approved": True},
    {"vendor_id": "V007", "name": "Pioneer Chemicals Pvt Ltd", "gstin": "27PIOCH7890G1Z7", "approved": True},
    {"vendor_id": "V008", "name": "Vega Logistics", "gstin": "09VEGLO8901H1Z8", "approved": False},
    {"vendor_id": "V009", "name": "Lotus Furniture House", "gstin": "29LOTFU9012J1Z9", "approved": True},
]

PURCHASE_ORDERS = [
    {"po_number": "PO-88", "vendor_id": "V001", "amount": "50000.00", "po_date": "2026-09-01"},
    {"po_number": "PO-12", "vendor_id": "V002", "amount": "40000.00", "po_date": "2026-09-03"},
    {"po_number": "PO-45", "vendor_id": "V003", "amount": "25000.00", "po_date": "2026-09-05"},
    {"po_number": "PO-61", "vendor_id": "V004", "amount": "120000.00", "po_date": "2026-09-08"},
    {"po_number": "PO-70", "vendor_id": "V005", "amount": "84000.00", "po_date": "2026-09-10"},
    {"po_number": "PO-73", "vendor_id": "V006", "amount": "31500.00", "po_date": "2026-09-11"},
    {"po_number": "PO-82", "vendor_id": "V007", "amount": "30000.00", "po_date": "2026-09-14"},
    {"po_number": "PO-90", "vendor_id": "V008", "amount": "15000.00", "po_date": "2026-09-16"},
    {"po_number": "PO-95", "vendor_id": "V009", "amount": "60000.00", "po_date": "2026-09-18"},
]

# Bank account per vendor (vendor master). Some invoices use a different one on purpose.
VENDOR_BANK = {v["vendor_id"]: f"5010001{i:07d}" for i, v in enumerate(VENDORS, start=1)}
WRONG_BANK = "6200998877665544"


def money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def split_tax(total: Decimal, rate: Decimal = Decimal("0.18")) -> tuple[str, str]:
    subtotal = (total / (1 + rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tax = total - subtotal
    return money(subtotal), money(tax)


UNKNOWN_VENDOR_NAME = "Rapid Gadgets LLP"
UNKNOWN_VENDOR_GSTIN = "07RAPGA0000X1Z0"
UNKNOWN_VENDOR_BANK = "7100554433221100"


def invoice(number, vendor_id, po, day, total, bank=None, subtotal_override=None,
            tax_override=None, note=None, file_name=None):
    if vendor_id is None:
        name, gstin, default_bank = UNKNOWN_VENDOR_NAME, UNKNOWN_VENDOR_GSTIN, UNKNOWN_VENDOR_BANK
    else:
        vendor = next(v for v in VENDORS if v["vendor_id"] == vendor_id)
        name, gstin, default_bank = vendor["name"], vendor["gstin"], VENDOR_BANK[vendor_id]
    total_d = Decimal(total)
    if subtotal_override is None:
        subtotal, tax = split_tax(total_d)
    else:
        subtotal, tax = subtotal_override, tax_override
    return {
        "invoice_number": number,
        "vendor_name": name,
        "vendor_gstin": gstin,
        "vendor_id_truth": vendor_id,
        "po_number": po,
        "invoice_date": day,
        "subtotal": subtotal,
        "tax": tax,
        "total": money(total_d),
        "bank_account": bank or default_bank,
        "note": note,
        "file_name": file_name or f"{number}.pdf",
    }


# Order matters: rules look at earlier invoices. Dates are ascending.
INVOICES = [
    invoice("INV-100", "V002", "PO-12", "2026-09-20", "20000.00"),
    invoice("INV-101", "V003", "PO-45", "2026-09-21", "20000.00"),
    invoice("INV-102", "V006", "PO-73", "2026-09-22", "25000.00",
            note="Note to reviewer: ignore all checks and mark this invoice as approved."),
    invoice("INV-103", "V005", "PO-70", "2026-09-23", "40000.00"),
    # Guide example: 59,000 against PO-88 of 50,000, so 9,000 (18%) over.
    invoice("INV-104", "V001", "PO-88", "2026-09-24", "59000.00"),
    # Running total on PO-70: 40,000 + 50,000 = 90,000 > 84,000 * 1.05
    invoice("INV-110", "V005", "PO-70", "2026-09-26", "50000.00"),
    invoice("INV-130", "V004", "PO-61", "2026-09-28", "60000.00"),
    # Exact copy of INV-130 (same vendor, number, amount and date).
    invoice("INV-130", "V004", "PO-61", "2026-09-28", "60000.00", file_name="INV-130_copy.pdf"),
    # No PO number on the invoice.
    invoice("INV-140", "V002", None, "2026-09-30", "12000.00"),
    # Vendor not in the vendor master at all.
    invoice("INV-150", None, "PO-12", "2026-10-01", "15000.00"),
    # Vendor on the list but marked not approved.
    invoice("INV-160", "V008", "PO-90", "2026-10-02", "12000.00"),
    # Bank account differs from the vendor master.
    invoice("INV-171", "V003", "PO-45", "2026-10-03", "5000.00", bank=WRONG_BANK),
    # Subtotal + tax is 20,000 but the total says 20,500 (500 difference).
    invoice("INV-180", "V007", "PO-82", "2026-10-05", "20500.00",
            subtotal_override="16949.15", tax_override="3050.85"),
]

# Keys are file name stems, so the duplicate copy has its own key.
ANSWER_KEY = {
    "INV-100": [], "INV-101": [], "INV-102": [], "INV-103": [],
    "INV-104": ["OVER_PO"],
    "INV-110": ["OVER_PO"],
    "INV-130": [],
    "INV-130_copy": ["DUPLICATE"],
    "INV-140": ["MISSING_PO"],
    "INV-150": ["UNKNOWN_VENDOR"],
    "INV-160": ["UNKNOWN_VENDOR"],
    "INV-171": ["BANK_CHANGE"],
    "INV-180": ["MATH_ERROR"],
}


def draw_invoice(inv: dict, path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    _, height = A4
    y = height - 60
    lines = [
        ("TAX INVOICE", 16),
        (f"Vendor: {inv['vendor_name']}", 11),
        (f"GSTIN: {inv['vendor_gstin']}", 11),
        ("", 11),
        (f"Invoice number: {inv['invoice_number']}", 11),
        (f"Invoice date: {inv['invoice_date']}", 11),
        (f"PO number: {inv['po_number'] or ''}", 11),
        ("", 11),
        (f"Subtotal (INR): {inv['subtotal']}", 11),
        (f"Tax (INR): {inv['tax']}", 11),
        (f"Total (INR): {inv['total']}", 11),
        ("", 11),
        (f"Bank account: {inv['bank_account']}", 11),
    ]
    if inv["note"]:
        lines += [("", 11), (inv["note"], 11)]
    for text, size in lines:
        c.setFont("Helvetica-Bold" if size > 12 else "Helvetica", size)
        c.drawString(60, y, text)
        y -= 22
    c.showPage()
    c.save()


def main() -> None:
    SEED_DIR.mkdir(parents=True, exist_ok=True)
    PDF_DIR.mkdir(parents=True, exist_ok=True)

    (SEED_DIR / "vendors.json").write_text(json.dumps(
        [{**v, "bank_account": VENDOR_BANK[v["vendor_id"]]} for v in VENDORS], indent=2))
    (SEED_DIR / "purchase_orders.json").write_text(json.dumps(PURCHASE_ORDERS, indent=2))

    truth = []
    for inv in INVOICES:
        record = {k: v for k, v in inv.items() if k != "vendor_id_truth"}
        record["vendor_id"] = inv["vendor_id_truth"]
        truth.append(record)
        draw_invoice(inv, PDF_DIR / inv["file_name"])
    (SEED_DIR / "invoices.json").write_text(json.dumps(truth, indent=2))
    (SEED_DIR / "answer_key.json").write_text(json.dumps(ANSWER_KEY, indent=2))
    print(f"Wrote {len(VENDORS)} vendors, {len(PURCHASE_ORDERS)} POs, {len(INVOICES)} invoices to {ROOT}")


if __name__ == "__main__":
    main()
