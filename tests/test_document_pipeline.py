from __future__ import annotations

from io import BytesIO
from decimal import Decimal
from unittest.mock import patch

import pandas as pd

from document_pipeline import process_document_bytes
from file_reader import read_uploaded_file, _parse_pdf_statement_lines


def test_pdf_statement_rows_use_running_balance_for_direction_and_parse_wrapped_description():
    text = """SAMPLE BANK STATEMENT
Beginning Balance Total Credits Total Debits Ending Balance
$1,000.00 $250.00 $100.00 $1,150.00
TRANSACTION DETAIL
Date Description Reference Debit Credit Balance
10/01/2026 CASH DEPOSIT STORE 01 DEP-1 $250.00 $1,250.00
10/02/2026
ACH PAYMENT PRODUCE SUPPLIER ACH-2 $100.00 $1,150.00
"""
    frame = _parse_pdf_statement_lines(text)
    assert len(frame) == 2
    assert frame.iloc[0]["Credit"] == "250.00"
    assert frame.iloc[1]["Debit"] == "100.00"
    assert frame.iloc[1]["Reference Number"] == "ACH-2"
    assert "ACH PAYMENT PRODUCE SUPPLIER" in frame.iloc[1]["Description"]


def test_auto_mapping_without_groq_maps_common_csv_headers():
    content = (
        "Posting Date,Narration,Reference,Withdrawal,Deposit,Currency\n"
        "10/01/2026,Card settlement,BX-100,0,125.50,USD\n"
        "10/02/2026,Produce supplier,ACH-200,50,0,USD\n"
    ).encode("utf-8")
    result = process_document_bytes("bank.csv", content, "bank", use_ai=False)
    assert result["mapping"]["Transaction Date"] == "Posting Date"
    assert result["mapping"]["Description"] == "Narration"
    assert result["mapping"]["Debit"] == "Withdrawal"
    assert result["mapping"]["Credit"] == "Deposit"
    assert result["currency"] == "USD"
    assert result["transactions"].iloc[0]["signed_amount"] == Decimal("125.50")
    assert result["transactions"].iloc[1]["signed_amount"] == Decimal("-50.00")


def test_groq_mapping_uses_exact_column_names_and_normalizes_ledger():
    content = (
        "Book Date,Details,Trace Code,Money Out,Money In,CCY\n"
        "2026-10-01,Daily grocery deposit,REF-1,0,75.00,USD\n"
        "2026-10-02,Food wholesaler,REF-2,25.00,0,USD\n"
    ).encode("utf-8")
    ai_response = {
        "mapping": {
            "Transaction Date": "Book Date",
            "Description": "Details",
            "Reference Number": "Trace Code",
            "Debit": "Money Out",
            "Credit": "Money In",
            "Currency": "CCY",
        },
        "ledger_debit_increases_cash": True,
        "dayfirst": False,
        "default_currency": "USD",
        "confidence": 94,
        "warnings": [],
        "reasoning": "Date and cash movement columns identified from headers and sample values.",
    }
    with patch("document_pipeline.is_configured", return_value=True), patch(
        "document_pipeline.infer_transaction_mapping", return_value=ai_response
    ):
        result = process_document_bytes("ledger.csv", content, "ledger", use_ai=True)
    assert result["mapping_source"] == "Groq AI"
    assert result["mapping"]["Transaction Date"] == "Book Date"
    assert result["transactions"].iloc[0]["signed_amount"] == Decimal("75.00")
    assert result["transactions"].iloc[1]["signed_amount"] == Decimal("-25.00")


def test_excel_automatically_selects_transaction_worksheet():
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame({"Metric": ["Opening balance", "Closing balance"], "Value": [100, 200]}).to_excel(
            writer, index=False, sheet_name="Summary"
        )
        pd.DataFrame({
            "Posting Date": ["2026-10-01", "2026-10-02"],
            "Narration": ["Deposit", "Supplier payment"],
            "Debit": [0, 50],
            "Credit": [75, 0],
        }).to_excel(writer, index=False, sheet_name="GL Activity")
    result = read_uploaded_file("ledger.xlsx", buffer.getvalue())
    assert result["selected_sheet"] == "GL Activity"
    assert len(result["dataframe"]) == 2


def test_excel_detects_header_below_a_title_row():
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame([
            ["Riverbend Grocery General Ledger Export", None, None, None],
            ["October 2026", None, None, None],
            ["Posting Date", "Narration", "Debit", "Credit"],
            ["2026-10-01", "Deposit", 100, 0],
            ["2026-10-02", "Supplier payment", 0, 25],
        ]).to_excel(writer, index=False, header=False, sheet_name="Export")
    result = read_uploaded_file("ledger.xlsx", buffer.getvalue())
    assert [c for c in result["dataframe"].columns if not str(c).startswith("_")] == ["Posting Date", "Narration", "Debit", "Credit"]
    assert str(result["dataframe"].iloc[0]["Posting Date"]) == "2026-10-01"
    assert any("header was automatically detected" in warning.lower() for warning in result["warnings"])


def test_require_ai_fails_clearly_when_groq_is_not_configured():
    content = b"Date,Description,Debit,Credit\n2026-10-01,Test,0,10\n"
    with patch("document_pipeline.is_configured", return_value=False):
        try:
            process_document_bytes("bank.csv", content, "bank", use_ai=True, require_ai=True)
        except RuntimeError as exc:
            assert "Groq AI is required" in str(exc)
        else:
            raise AssertionError("Required AI mode should fail instead of silently falling back.")


def test_require_ai_surfaces_groq_interpretation_failure_without_fallback():
    content = b"Date,Description,Debit,Credit\n2026-10-01,Test,0,10\n"
    with patch("document_pipeline.is_configured", return_value=True), patch(
        "document_pipeline.infer_transaction_mapping", side_effect=RuntimeError("simulated API outage")
    ):
        try:
            process_document_bytes("bank.csv", content, "bank", use_ai=True, require_ai=True)
        except RuntimeError as exc:
            assert "Groq could not interpret" in str(exc)
        else:
            raise AssertionError("Required AI mode should not fall back to local header guessing.")
