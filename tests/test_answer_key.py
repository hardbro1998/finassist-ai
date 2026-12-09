"""Checks the rules engine against the planted-error answer key. Needs generated data (data/seed/)."""

from pathlib import Path

import pytest

from tests.run_eval import run_rule_checks

SEED = Path(__file__).resolve().parents[1] / "data" / "seed" / "answer_key.json"


@pytest.mark.skipif(not SEED.exists(), reason="Run python -m data.generate_data first")
def test_every_planted_error_is_caught():
    report = run_rule_checks()
    assert report["planted_caught"] == report["planted_errors"]


@pytest.mark.skipif(not SEED.exists(), reason="Run python -m data.generate_data first")
def test_clean_invoices_are_not_flagged():
    report = run_rule_checks()
    assert report["clean_wrongly_flagged"] == []
