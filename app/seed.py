"""Load the synthetic data from data/seed/ into the database.

Run after generate_data.py and after the database is up:
    python -m app.seed            (refuses if data already exists)
    python -m app.seed --reset    (clears vendors, POs, invoices and flags first; keeps audit_log)

Flags are computed with the same rules engine the upload uses, but no LLM is called.
"""

import argparse
import json
from pathlib import Path

import oracledb

from app import extract, rules
from app.db import fetch_one, get_connection, init_db, write_audit

SEED_DIR = Path(__file__).resolve().parents[1] / "data" / "seed"


def _load(name: str):
    return json.loads((SEED_DIR / name).read_text(encoding="utf-8"))


def seed(reset: bool) -> None:
    vendors_json = _load("vendors.json")
    pos_json = _load("purchase_orders.json")
    invoices_json = _load("invoices.json")

    with get_connection() as conn:
        cur = conn.cursor()
        existing = fetch_one(conn, "SELECT COUNT(*) AS n FROM vendors")
        if existing and existing["n"] and not reset:
            raise SystemExit("Seed data already present. Re-run with --reset to replace it.")
        if reset:
            for table in ("flags", "invoices", "purchase_orders", "vendors"):
                cur.execute(f"DELETE FROM {table}")

        for v in vendors_json:
            cur.execute(
                "INSERT INTO vendors (vendor_id, name, gstin, bank_account, approved) "
                "VALUES (:vendor_id, :name, :gstin, :bank_account, :approved)",
                {"vendor_id": v["vendor_id"], "name": v["name"], "gstin": v["gstin"],
                 "bank_account": v["bank_account"], "approved": 1 if v["approved"] else 0},
            )
        for po in pos_json:
            cur.execute(
                "INSERT INTO purchase_orders (po_number, vendor_id, amount, po_date) "
                "VALUES (:po_number, :vendor_id, :amount, TO_DATE(:po_date, 'YYYY-MM-DD'))",
                {"po_number": po["po_number"], "vendor_id": po["vendor_id"],
                 "amount": po["amount"], "po_date": po["po_date"]},
            )
        conn.commit()

        vendors, purchase_orders = _reference(conn)
        prior: list[dict] = []
        for inv in invoices_json:
            fields, missing = extract.normalise(inv)
            if missing:
                raise SystemExit(f"Seed invoice {inv['invoice_number']} is missing {missing}")
            vendor_id = inv.get("vendor_id")
            record = {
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
            flags = rules.check_invoice(record, purchase_orders, vendors, prior)
            status = rules.status_for(flags)
            new_id = cur.var(oracledb.NUMBER)
            cur.execute(
                """
                INSERT INTO invoices (invoice_number, vendor_id, vendor_name, po_number, invoice_date,
                                      subtotal, tax, total, bank_account, file_name, status)
                VALUES (:invoice_number, :vendor_id, :vendor_name, :po_number, :invoice_date,
                        :subtotal, :tax, :total, :bank_account, :file_name, :status)
                RETURNING invoice_id INTO :new_id
                """,
                {**record, "file_name": inv["file_name"], "status": status, "new_id": new_id},
            )
            invoice_id = int(new_id.getvalue()[0])
            for f in flags:
                cur.execute(
                    "INSERT INTO flags (invoice_id, rule_code, detail) VALUES (:id, :code, :detail)",
                    {"id": invoice_id, "code": f.rule_code, "detail": f.detail[:1000]},
                )
            prior.append(record)
            print(f"{inv['file_name']:<22} {status:<20} {[f.rule_code for f in flags]}")

        write_audit(conn, "seed", "SEED", f"{len(invoices_json)} invoices loaded")
        conn.commit()


def _reference(conn):
    from app.service import _load_reference  # reuse the same loader as the API
    return _load_reference(conn)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    init_db()
    seed(reset=args.reset)
