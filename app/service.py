"""Business logic: upload and check invoices, answer questions, draft emails, record decisions.

Every database write also writes an audit_log row. Amounts are Decimal throughout.
"""

import logging
from decimal import Decimal

import oracledb

from app import extract, rag, rules
from app.db import fetch_all, fetch_one, get_connection, write_audit
from app.llm import generate
from app.prompts import render

log = logging.getLogger(__name__)

EXTRACT_VERSION = "v1"
EXPLAIN_VERSION = "v1"
EMAIL_VERSION = "v1"


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass


# ---------- reference data ----------

def _load_reference(conn):
    vendors = {}
    for r in fetch_all(conn, "SELECT vendor_id, name, gstin, bank_account, approved FROM vendors"):
        vendors[r["vendor_id"]] = {
            "name": r["name"],
            "gstin": r["gstin"],
            "bank_account": r["bank_account"],
            "approved": bool(r["approved"]),
        }
    purchase_orders = {}
    for r in fetch_all(conn, "SELECT po_number, vendor_id, amount FROM purchase_orders"):
        purchase_orders[r["po_number"]] = {
            "vendor_id": r["vendor_id"],
            "amount": rules.to_decimal(r["amount"]),
        }
    return vendors, purchase_orders


def _find_vendor_id(vendors: dict, name: str, gstin: str | None) -> str | None:
    if gstin:
        for vendor_id, v in vendors.items():
            if v["gstin"] and v["gstin"].upper() == gstin.upper():
                return vendor_id
    for vendor_id, v in vendors.items():
        if v["name"].lower() == name.lower():
            return vendor_id
    return None


def _load_prior_invoices(conn) -> list[dict]:
    rows = fetch_all(
        conn,
        "SELECT invoice_number, vendor_id, po_number, invoice_date, total FROM invoices ORDER BY invoice_id",
    )
    return [
        {
            "invoice_number": r["invoice_number"],
            "vendor_id": r["vendor_id"],
            "po_number": r["po_number"],
            "invoice_date": rules.to_date(r["invoice_date"]),
            "total": rules.to_decimal(r["total"]),
        }
        for r in rows
    ]


# ---------- explanations ----------

def _format_facts(inv: dict) -> str:
    return "\n".join([
        f"Invoice number: {inv['invoice_number']}",
        f"Vendor: {inv['vendor_name']}",
        f"PO number: {inv.get('po_number') or 'none'}",
        f"Invoice date: {inv['invoice_date']}",
        f"Subtotal: INR {inv['subtotal']}",
        f"Tax: INR {inv['tax']}",
        f"Total: INR {inv['total']}",
        f"Bank account on invoice: {inv['bank_account']}",
    ])


def _format_flags(flags: list[rules.Flag]) -> str:
    return "\n".join(f"{f.rule_code}: {f.detail}" for f in flags) or "No flags. All checks passed."


def _explain(inv: dict, flags: list[rules.Flag]) -> str:
    try:
        query = " ".join(rules.RULE_DESCRIPTIONS[f.rule_code] for f in flags) or "invoice approval and checks"
        docs = rag.retrieve(query)
        prompt = render(
            "explain", version=EXPLAIN_VERSION,
            facts=_format_facts(inv), flags=_format_flags(flags), context=rag.format_context(docs),
        )
        return generate(prompt)[:4000]
    except Exception:
        log.exception("Explanation failed; storing a placeholder")
        return "Explanation unavailable. The checks above are still valid. Try again later."


# ---------- upload ----------

def process_upload(data: bytes, file_name: str, corrections: dict, user: str) -> dict:
    text = extract.read_pdf_text(data)
    if not text:
        raise BadRequest("The PDF has no readable text. Scanned bills need OCR, which is a later step.")

    extracted = extract.extract_fields(text)
    merged = extract.apply_corrections(extracted, corrections)
    fields, missing = extract.normalise(merged)
    if missing:
        # Nothing is stored until the user supplies the missing values.
        return {
            "status": "Needs correction",
            "missing_fields": missing,
            "fields": {k: (str(v) if v is not None else None) for k, v in fields.items()},
            "file_name": file_name,
        }

    with get_connection() as conn:
        vendors, purchase_orders = _load_reference(conn)
        prior = _load_prior_invoices(conn)
        vendor_id = _find_vendor_id(vendors, fields["vendor_name"], fields.get("vendor_gstin"))
        inv = {
            "invoice_number": fields["invoice_number"],
            "vendor_id": vendor_id,
            "vendor_name": fields["vendor_name"],
            "po_number": fields.get("po_number"),
            "invoice_date": fields["invoice_date"],
            "subtotal": fields["subtotal"],
            "tax": fields["tax"],
            "total": fields["total"],
            "bank_account": fields["bank_account"],
        }
        flags = rules.check_invoice(inv, purchase_orders, vendors, prior)
        status = rules.status_for(flags)
        explanation = _explain(inv, flags)

        cur = conn.cursor()
        new_id = cur.var(oracledb.NUMBER)
        cur.execute(
            """
            INSERT INTO invoices (invoice_number, vendor_id, vendor_name, po_number, invoice_date,
                                  subtotal, tax, total, bank_account, file_name, status, explanation)
            VALUES (:invoice_number, :vendor_id, :vendor_name, :po_number, :invoice_date,
                    :subtotal, :tax, :total, :bank_account, :file_name, :status, :explanation)
            RETURNING invoice_id INTO :new_id
            """,
            {**inv, "file_name": file_name[:200], "status": status,
             "explanation": explanation, "new_id": new_id},
        )
        invoice_id = int(new_id.getvalue()[0])
        if flags:
            cur.executemany(
                "INSERT INTO flags (invoice_id, rule_code, detail) VALUES (:invoice_id, :rule_code, :detail)",
                [{"invoice_id": invoice_id, "rule_code": f.rule_code, "detail": f.detail[:1000]} for f in flags],
            )
        write_audit(conn, user, "UPLOAD", f"{inv['invoice_number']} -> {status} ({len(flags)} flags)")
        conn.commit()

    return get_invoice(invoice_id)


# ---------- reads ----------

def list_invoices(status: str | None = None) -> list[dict]:
    sql = ("SELECT invoice_id, invoice_number, vendor_name, po_number, invoice_date, total, status, decision "
           "FROM invoices")
    params = {}
    if status:
        sql += " WHERE status = :status"
        params["status"] = status
    sql += " ORDER BY invoice_id DESC"
    with get_connection() as conn:
        return fetch_all(conn, sql, params)


def get_invoice(invoice_id: int) -> dict:
    with get_connection() as conn:
        row = fetch_one(
            conn,
            """
            SELECT invoice_id, invoice_number, vendor_id, vendor_name, po_number, invoice_date,
                   subtotal, tax, total, bank_account, file_name, status, explanation,
                   decision, decision_comment, created_at
            FROM invoices WHERE invoice_id = :id
            """,
            {"id": invoice_id},
        )
        if row is None:
            raise NotFound(f"Invoice {invoice_id} not found")
        row["flags"] = fetch_all(
            conn,
            "SELECT rule_code, detail FROM flags WHERE invoice_id = :id ORDER BY flag_id",
            {"id": invoice_id},
        )
    return row


# ---------- chat ----------

def answer_question(question: str, invoice_id: int | None, user: str, version: str | None = None) -> dict:
    docs = rag.retrieve(question)
    facts = "None"
    if invoice_id is not None:
        inv = get_invoice(invoice_id)
        flag_text = "\n".join(f"{f['rule_code']}: {f['detail']}" for f in inv["flags"]) or "No flags."
        facts = f"{_format_facts({**inv, 'po_number': inv['po_number']})}\nChecks:\n{flag_text}"

    prompt = render(
        "answer", version=version,
        facts=facts, context=rag.format_context(docs), question=question,
    )
    answer = generate(prompt)
    sources = sorted({(d.metadata.get("section", ""), d.metadata.get("title", "")) for d in docs})

    with get_connection() as conn:
        write_audit(conn, user, "CHAT", question[:500])
        conn.commit()
    return {
        "answer": answer,
        "sources": [{"section": s, "title": t} for s, t in sources],
    }


def save_feedback(question: str, answer: str, rating: int, user: str) -> None:
    with get_connection() as conn:
        conn.cursor().execute(
            "INSERT INTO feedback (question, answer, rating) VALUES (:q, :a, :r)",
            {"q": question[:2000], "a": answer[:4000], "r": rating},
        )
        write_audit(conn, user, "FEEDBACK", f"rating {rating}")
        conn.commit()


# ---------- email and decision ----------

def draft_vendor_email(invoice_id: int, user: str) -> dict:
    inv = get_invoice(invoice_id)
    if not inv["flags"]:
        raise BadRequest("This invoice has no flags, so there is nothing to ask the vendor about.")

    flags = [rules.Flag(f["rule_code"], f["detail"]) for f in inv["flags"]]
    docs = rag.retrieve(" ".join(rules.RULE_DESCRIPTIONS[f.rule_code] for f in flags))
    prompt = render(
        "email", version=EMAIL_VERSION,
        facts=_format_facts(inv), flags=_format_flags(flags), context=rag.format_context(docs),
    )
    draft = generate(prompt)

    with get_connection() as conn:
        write_audit(conn, user, "EMAIL_DRAFT", inv["invoice_number"])
        conn.commit()
    return {"draft": draft, "note": "This is a draft only. Nothing has been sent."}


def record_decision(invoice_id: int, decision: str, comment: str, user: str) -> dict:
    if decision not in ("Approved", "Rejected"):
        raise BadRequest("Decision must be Approved or Rejected")
    if not comment.strip():
        raise BadRequest("A comment is required for a decision")
    get_invoice(invoice_id)  # raises NotFound if missing

    with get_connection() as conn:
        conn.cursor().execute(
            """
            UPDATE invoices SET status = :status, decision = :decision, decision_comment = :dcomment
            WHERE invoice_id = :id
            """,
            {"status": decision, "decision": decision, "dcomment": comment[:1000], "id": invoice_id},
        )
        write_audit(conn, user, "DECISION", f"invoice {invoice_id}: {decision}")
        conn.commit()
    return get_invoice(invoice_id)
