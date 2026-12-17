from datetime import date
from decimal import Decimal
import pandas as pd

from reconciliation import reconcile, validate_match_group


def txn(tid, amount, desc, source, day=date(2026, 1, 1), currency="PKR", ref=""):
    return {
        "transaction_id": tid, "signed_amount": Decimal(str(amount)), "transaction_date": day,
        "description": desc, "reference_number": ref, "currency": currency,
    }


def test_exact_match_is_suggestion_not_approval():
    bank = pd.DataFrame([txn("b1", "100", "ABC PAYMENT", "bank", ref="R1")])
    ledger = pd.DataFrame([txn("l1", "100", "ABC PAYMENT", "ledger", ref="R1")])
    matches = reconcile(bank, ledger)
    assert len(matches) == 1
    assert matches[0]["match_type"] == "Exact"
    assert matches[0]["status"] == "Pending review"


def test_different_currencies_never_match():
    bank = pd.DataFrame([txn("b1", "100", "ABC", "bank", currency="PKR")])
    ledger = pd.DataFrame([txn("l1", "100", "ABC", "ledger", currency="USD")])
    assert reconcile(bank, ledger) == []


def test_one_to_many_match():
    bank = pd.DataFrame([txn("b1", "100", "BATCH DEPOSIT", "bank")])
    ledger = pd.DataFrame([txn("l1", "40", "PART A", "ledger"), txn("l2", "60", "PART B", "ledger")])
    matches = reconcile(bank, ledger, max_group_size=3)
    assert len(matches) == 1
    assert matches[0]["match_type"] == "One-to-many"


def test_many_to_one_match():
    bank = pd.DataFrame([txn("b1", "40", "PART A", "bank"), txn("b2", "60", "PART B", "bank")])
    ledger = pd.DataFrame([txn("l1", "100", "BATCH DEPOSIT", "ledger")])
    matches = reconcile(bank, ledger, max_group_size=3)
    assert len(matches) == 1
    assert matches[0]["match_type"] == "Many-to-one"


def test_manual_group_totals_and_currency_validation():
    good, _ = validate_match_group([txn("b", "100", "x", "bank")], [txn("l", "100", "x", "ledger")])
    bad, _ = validate_match_group([txn("b", "100", "x", "bank")], [txn("l", "100", "x", "ledger", currency="USD")])
    assert good is True
    assert bad is False


def test_unspecified_currency_is_not_matched():
    bank = pd.DataFrame([txn("b1", "100", "ABC", "bank", currency="UNSPECIFIED")])
    ledger = pd.DataFrame([txn("l1", "100", "ABC", "ledger", currency="UNSPECIFIED")])
    assert reconcile(bank, ledger) == []
    valid, message = validate_match_group(bank.to_dict("records"), ledger.to_dict("records"))
    assert valid is False
    assert "Currency is missing" in message
