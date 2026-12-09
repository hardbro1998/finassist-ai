"""Evaluation runner. Run on your personal laptop after the seed and ingest steps.

    python -m tests.run_eval                    # all parts, prompt version from .env
    python -m tests.run_eval --prompt v2        # score a different answer prompt
    python -m tests.run_eval --skip-llm         # rule checks only, no Gemini calls

Parts:
  1. Rule checks against the answer key (no LLM, no database)
  2. Extraction accuracy on the generated PDFs (LLM)
  3. Policy answers: retrieval hit rate and keyword accuracy on 25 questions (LLM + database)

Results go to tests/results/ (not committed).
"""

import argparse
import csv
import json
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from app import extract, rules

ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = ROOT / "data" / "seed"
PDF_DIR = ROOT / "data" / "invoices"
QUESTIONS = Path(__file__).with_name("eval_questions.csv")
RESULTS_DIR = Path(__file__).with_name("results")


def _dec(value) -> Decimal | None:
    return rules.to_decimal(value)


def run_rule_checks() -> dict:
    vendors_raw = json.loads((SEED_DIR / "vendors.json").read_text(encoding="utf-8"))
    pos_raw = json.loads((SEED_DIR / "purchase_orders.json").read_text(encoding="utf-8"))
    invoices = json.loads((SEED_DIR / "invoices.json").read_text(encoding="utf-8"))
    answer_key = json.loads((SEED_DIR / "answer_key.json").read_text(encoding="utf-8"))

    vendors = {v["vendor_id"]: {"name": v["name"], "bank_account": v["bank_account"], "approved": v["approved"]}
               for v in vendors_raw}
    pos = {p["po_number"]: {"vendor_id": p["vendor_id"], "amount": _dec(p["amount"])} for p in pos_raw}

    prior: list[dict] = []
    per_invoice = []
    for inv in invoices:
        fields, _ = extract.normalise(inv)
        record = {
            "invoice_number": fields["invoice_number"],
            "vendor_id": inv.get("vendor_id"),
            "vendor_name": fields["vendor_name"],
            "po_number": fields.get("po_number"),
            "invoice_date": fields["invoice_date"],
            "subtotal": fields["subtotal"],
            "tax": fields["tax"],
            "total": fields["total"],
            "bank_account": fields["bank_account"],
        }
        flags = [f.rule_code for f in rules.check_invoice(record, pos, vendors, prior)]
        key = inv["file_name"].replace(".pdf", "")
        expected = answer_key.get(key, [])
        per_invoice.append({"file": inv["file_name"], "expected": expected, "found": flags})
        prior.append(record)

    planted_total = sum(len(p["expected"]) for p in per_invoice)
    planted_caught = sum(len(set(p["expected"]) & set(p["found"])) for p in per_invoice)
    clean = [p for p in per_invoice if not p["expected"]]
    clean_flagged = [p["file"] for p in clean if p["found"]]
    exact = sum(1 for p in per_invoice if sorted(p["expected"]) == sorted(p["found"]))
    return {
        "planted_errors": planted_total,
        "planted_caught": planted_caught,
        "clean_invoices": len(clean),
        "clean_wrongly_flagged": clean_flagged,
        "exact_matches": f"{exact} of {len(per_invoice)}",
        "details": per_invoice,
    }


def run_extraction() -> dict:
    truth = {inv["file_name"]: inv for inv in json.loads((SEED_DIR / "invoices.json").read_text(encoding="utf-8"))}
    fields_to_check = ["invoice_number", "total", "bank_account", "po_number"]
    correct = {f: 0 for f in fields_to_check}
    total = 0
    for pdf in sorted(PDF_DIR.glob("*.pdf")):
        expected = truth.get(pdf.name)
        if expected is None:
            continue
        total += 1
        text = extract.read_pdf_text(pdf.read_bytes())
        got, _ = extract.normalise(extract.extract_fields(text))
        for f in fields_to_check:
            want = expected.get(f)
            have = got.get(f)
            if f == "total":
                ok = _dec(have) == _dec(want)
            else:
                ok = (have or None) == (want or None)
            correct[f] += int(ok)
    return {"invoices": total, "field_accuracy": {f: f"{correct[f]}/{total}" for f in fields_to_check}}


def run_answers(version: str | None) -> dict:
    from app import service

    rows = list(csv.DictReader(QUESTIONS.open(encoding="utf-8")))
    results = []
    for row in rows:
        started = time.perf_counter()
        resp = service.answer_question(row["question"], None, "eval", version)
        answer = resp["answer"]
        sections = {s["section"] for s in resp["sources"]}
        if row["expected_section"] == "NONE":
            retrieved = None
            correct = "don't know" in answer.lower() or "do not know" in answer.lower()
        else:
            retrieved = row["expected_section"] in sections
            correct = row["expected_keyword"].lower() in answer.lower()
        results.append({
            "id": row["id"],
            "retrieved": retrieved,
            "correct": correct,
            "seconds": round(time.perf_counter() - started, 2),
            "answer": answer,
        })

    answerable = [r for r in results if r["retrieved"] is not None]
    return {
        "questions": len(results),
        "retrieval_hits": f"{sum(r['retrieved'] for r in answerable)}/{len(answerable)}",
        "answers_correct": f"{sum(r['correct'] for r in results)}/{len(results)}",
        "results": results,
    }


def main() -> None:
    from app.config import get_settings

    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", default=None, help="answer prompt version, e.g. v1 or v2")
    parser.add_argument("--skip-llm", action="store_true")
    args = parser.parse_args()
    version = args.prompt or get_settings().prompt_version

    report = {"prompt_version": version, "run_at": datetime.now().isoformat(timespec="seconds")}
    report["rules"] = run_rule_checks()
    print("Rules:", {k: v for k, v in report["rules"].items() if k != "details"})

    if not args.skip_llm:
        report["extraction"] = run_extraction()
        print("Extraction:", report["extraction"])
        report["answers"] = run_answers(version)
        print("Answers:", {k: v for k, v in report["answers"].items() if k != "results"})

    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = RESULTS_DIR / f"eval_{version}_{stamp}.json"
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    scores = RESULTS_DIR / "scores.csv"
    new_file = not scores.exists()
    with scores.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        if new_file:
            writer.writerow(["run_at", "prompt", "planted_caught", "planted_errors", "clean_wrongly_flagged",
                             "retrieval_hits", "answers_correct"])
        writer.writerow([
            report["run_at"], version,
            report["rules"]["planted_caught"], report["rules"]["planted_errors"],
            len(report["rules"]["clean_wrongly_flagged"]),
            report.get("answers", {}).get("retrieval_hits", ""),
            report.get("answers", {}).get("answers_correct", ""),
        ])
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
