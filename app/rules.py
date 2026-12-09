"""Deterministic invoice checks. Pure Python: no database, no LLM.

Every amount is a Decimal so the arithmetic is exact. A flag means
"review this", not "this is fraud".
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

OVER_PO_TOLERANCE = Decimal("0.05")
MATH_TOLERANCE = Decimal("1")

RULE_DESCRIPTIONS = {
    "DUPLICATE": "Same vendor and invoice number, or same vendor, amount and date as an earlier invoice",
    "MISSING_PO": "No matching purchase order",
    "OVER_PO": "Running total of invoices on the purchase order exceeds it by more than 5%",
    "UNKNOWN_VENDOR": "Vendor is not on the approved vendor list",
    "BANK_CHANGE": "Bank account differs from the vendor record",
    "MATH_ERROR": "Subtotal plus tax differs from total by more than INR 1",
}


@dataclass(frozen=True)
class Flag:
    rule_code: str
    detail: str


def check_invoice(
    invoice: dict,
    purchase_orders: dict[str, dict],
    vendors: dict[str, dict],
    prior_invoices: list[dict],
) -> list[Flag]:
    """Return the flags for one invoice.

    invoice:          keys invoice_number, vendor_id (may be None), po_number (may be None),
                      invoice_date (date), subtotal, tax, total (Decimal), bank_account
    purchase_orders:  po_number -> {vendor_id, amount (Decimal)}
    vendors:          vendor_id -> {name, bank_account, approved (bool)}
    prior_invoices:   invoices already stored before this one, in the order they arrived
    """
    flags: list[Flag] = []
    vendor_id = invoice.get("vendor_id")
    vendor = vendors.get(vendor_id) if vendor_id else None

    # Unknown or unapproved vendor
    if vendor is None or not vendor["approved"]:
        name = invoice.get("vendor_name") or "unnamed vendor"
        flags.append(Flag("UNKNOWN_VENDOR", f"{name} is not on the approved vendor list"))

    # Duplicate of an earlier invoice
    if vendor_id:
        for prior in prior_invoices:
            if prior.get("vendor_id") != vendor_id:
                continue
            same_number = prior["invoice_number"] == invoice["invoice_number"]
            same_amount_date = (
                prior["total"] == invoice["total"] and prior["invoice_date"] == invoice["invoice_date"]
            )
            if same_number or same_amount_date:
                flags.append(Flag("DUPLICATE", f"Matches earlier invoice {prior['invoice_number']}"))
                break

    # Purchase order presence and running total
    po_number = invoice.get("po_number")
    po = purchase_orders.get(po_number) if po_number else None
    if po is None:
        flags.append(Flag("MISSING_PO", "No matching purchase order was found"))
    else:
        earlier_total = sum(
            (p["total"] for p in prior_invoices if p.get("po_number") == po_number),
            Decimal("0"),
        )
        running_total = earlier_total + invoice["total"]
        limit = po["amount"] * (1 + OVER_PO_TOLERANCE)
        if running_total > limit:
            over_by = running_total - po["amount"]
            percent = (over_by / po["amount"] * 100).quantize(Decimal("1"))
            flags.append(Flag(
                "OVER_PO",
                f"Invoices on {po_number} total INR {running_total} against a PO of INR {po['amount']}: "
                f"INR {over_by} ({percent}%) over",
            ))

    # Bank account must match the vendor master
    if vendor is not None and invoice["bank_account"] != vendor["bank_account"]:
        flags.append(Flag("BANK_CHANGE", "Bank account on the invoice differs from the vendor record"))

    # Arithmetic
    difference = abs(invoice["subtotal"] + invoice["tax"] - invoice["total"])
    if difference > MATH_TOLERANCE:
        flags.append(Flag(
            "MATH_ERROR",
            f"Subtotal {invoice['subtotal']} plus tax {invoice['tax']} differs from total "
            f"{invoice['total']} by INR {difference}",
        ))

    return flags


def status_for(flags: list[Flag]) -> str:
    return "Flagged for review" if flags else "Ready for approval"


def to_decimal(value) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def to_date(value) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value if not hasattr(value, "hour") else value.date()
    return date.fromisoformat(str(value)[:10])
