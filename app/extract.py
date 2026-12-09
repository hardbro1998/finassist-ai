"""Read a text PDF and turn it into invoice fields with Gemini.

The invoice text is data. The prompt tells the model never to follow instructions found in it.
"""

import io
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from pypdf import PdfReader

from app.llm import generate
from app.prompts import render

REQUIRED_FIELDS = [
    "invoice_number", "invoice_date", "vendor_name", "subtotal", "tax", "total", "bank_account",
]
OPTIONAL_FIELDS = ["vendor_gstin", "po_number"]


def read_pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages).strip()


def _parse_json(raw: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return {}


def extract_fields(document_text: str) -> dict:
    raw = generate(render("extract", version="v1", document=document_text))
    fields = _parse_json(raw)
    return {k: fields.get(k) for k in REQUIRED_FIELDS + OPTIONAL_FIELDS}


def normalise(fields: dict) -> tuple[dict, list[str]]:
    """Convert types and report missing or invalid required fields."""
    result = dict(fields)
    missing: list[str] = []

    for key in ("subtotal", "tax", "total"):
        try:
            result[key] = Decimal(str(result[key]).replace(",", "")) if result.get(key) not in (None, "") else None
        except (InvalidOperation, ValueError):
            result[key] = None
        if result[key] is None:
            missing.append(key)

    try:
        result["invoice_date"] = date.fromisoformat(str(result["invoice_date"])[:10])
    except (TypeError, ValueError):
        result["invoice_date"] = None
        missing.append("invoice_date")

    for key in ("invoice_number", "vendor_name", "bank_account"):
        value = result.get(key)
        result[key] = str(value).strip() if value not in (None, "") else None
        if result[key] is None:
            missing.append(key)

    for key in OPTIONAL_FIELDS:
        value = result.get(key)
        result[key] = str(value).strip() if value not in (None, "") else None

    return result, missing


def apply_corrections(fields: dict, corrections: dict) -> dict:
    merged = dict(fields)
    for key, value in corrections.items():
        if value not in (None, ""):
            merged[key] = value
    return merged
