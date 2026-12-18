from decimal import Decimal
import pandas as pd

from data_cleaning import parse_decimal, parse_transaction_date, normalize_transactions, suggest_column_mapping


def test_parse_decimal_formats():
    assert parse_decimal("1,234.56") == Decimal("1234.56")
    assert parse_decimal("1.234,56") == Decimal("1234.56")
    assert parse_decimal("(250.00)") == Decimal("-250.00")
    assert parse_decimal("-") is None


def test_parse_date_day_first():
    assert str(parse_transaction_date("31/12/2025")) == "2025-12-31"


def test_bank_signed_amount_credits_positive_debits_negative():
    frame = pd.DataFrame({"Date": ["01/01/2026", "02/01/2026"], "Debit": ["100", None], "Credit": [None, "75"], "Narration": ["Paid", "Received"]})
    mapping = {"Transaction Date": "Date", "Debit": "Debit", "Credit": "Credit", "Description": "Narration"}
    result = normalize_transactions(frame, mapping, "bank")
    assert result.loc[0, "signed_amount"] == Decimal("-100")
    assert result.loc[1, "signed_amount"] == Decimal("75")


def test_ledger_debit_sign_convention():
    frame = pd.DataFrame({"Date": ["01/01/2026"], "Dr": ["100"], "Cr": ["0"]})
    mapping = {"Transaction Date": "Date", "Debit": "Dr", "Credit": "Cr"}
    result = normalize_transactions(frame, mapping, "ledger", ledger_debit_increases_cash=True)
    assert result.loc[0, "signed_amount"] == Decimal("100")
    result2 = normalize_transactions(frame, mapping, "ledger", ledger_debit_increases_cash=False)
    assert result2.loc[0, "signed_amount"] == Decimal("-100")


def test_mapping_suggestion():
    found = suggest_column_mapping(["Posting Date", "Narration", "Debit Amount", "Credit Amount"])
    assert found["Transaction Date"] == "Posting Date"
    assert found["Description"] == "Narration"


def test_amount_and_transaction_type_follow_ledger_sign_convention():
    frame = pd.DataFrame({"Date": ["01/01/2026", "02/01/2026"], "Amount": ["100", "75"], "Type": ["Debit", "Credit"]})
    mapping = {"Transaction Date": "Date", "Amount": "Amount", "Transaction Type": "Type"}
    ledger = normalize_transactions(frame, mapping, "ledger", ledger_debit_increases_cash=True)
    assert ledger.loc[0, "signed_amount"] == Decimal("100")
    assert ledger.loc[1, "signed_amount"] == Decimal("-75")
    bank = normalize_transactions(frame, mapping, "bank")
    assert bank.loc[0, "signed_amount"] == Decimal("-100")
    assert bank.loc[1, "signed_amount"] == Decimal("75")


def test_duplicate_detection_flags_all_duplicate_rows_without_deleting():
    frame = pd.DataFrame({"Date": ["01/01/2026", "01/01/2026"], "Amount": ["50.00", "50.00"], "Description": ["Same", "Same"]})
    mapping = {"Transaction Date": "Date", "Amount": "Amount", "Description": "Description"}
    result = normalize_transactions(frame, mapping, "bank")
    assert len(result) == 2
    assert result["is_duplicate"].tolist() == [True, True]
