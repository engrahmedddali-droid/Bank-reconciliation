from datetime import date
from decimal import Decimal
from io import BytesIO
import pandas as pd
from openpyxl import load_workbook

from exception_manager import build_exceptions
from report_export import build_excel_report


def row(tid, source, amount, ref="REF-1", desc="Customer receipt", currency="USD"):
    return {
        "transaction_id": tid, "source": source, "source_file": f"{source}.xlsx", "source_row": 2,
        "transaction_date": date(2026, 10, 1), "value_date": None,
        "description": desc, "reference_number": ref, "signed_amount": Decimal(str(amount)),
        "debit": None, "credit": None, "currency": currency, "transaction_type": "",
        "is_duplicate": False, "extraction_warning": "", "original_data": {"Narrative": desc},
    }


def test_unmatched_ledger_is_potential_timing_difference():
    bank = pd.DataFrame([row("b1", "bank", 500)])
    ledger = pd.DataFrame([row("l1", "ledger", 500), row("l2", "ledger", 300, ref="REF-2")])
    exceptions = build_exceptions(bank, ledger, [])
    assert any(x["category"] == "Potential deposit in transit" for x in exceptions)


def test_amount_difference_exception_is_created():
    bank = pd.DataFrame([row("b1", "bank", 500, ref="REF-X")])
    ledger = pd.DataFrame([row("l1", "ledger", 450, ref="REF-X")])
    exceptions = build_exceptions(bank, ledger, [])
    assert any(x["category"] in {"Amount difference", "Possible partial payment"} and x["difference"] == Decimal("50") for x in exceptions)


def test_excel_workpaper_contains_full_finance_sheets_and_review_status():
    bank = pd.DataFrame([row("b1", "bank", 500)])
    ledger = pd.DataFrame([row("l1", "ledger", 500)])
    match = {
        "match_id": "M-1", "bank_ids": ["b1"], "ledger_ids": ["l1"], "match_type": "Exact",
        "match_pass": 2, "pass_label": "Pass 2 — Same amount and date; reference differs or is missing",
        "approval_method": "Finance review required", "auto_approved": False,
        "confidence_score": 98, "confidence_category": "High confidence", "status": "Pending review",
        "evidence": {"amounts_equal": True}, "reviewer_comment": "",
    }
    summary = {
        "reporting_period": "01 Oct 2026", "reconciliation_status": "Finance review required",
        "bank_transaction_count": 1, "ledger_transaction_count": 1, "approved_match_groups": 0,
        "suggested_match_groups": 1, "rejected_match_groups": 0, "unmatched_bank_rows": 1,
        "unmatched_ledger_rows": 1, "open_exceptions": 1, "unmatched_bank_net_amount": "500",
        "unmatched_ledger_net_amount": "500", "bank_net_activity": "500", "ledger_net_activity": "500",
        "approved_row_completion_percent": 0, "generated_at_utc": "2026-10-01T00:00:00+00:00",
        "bank_file": "bank.csv", "ledger_file": "ledger.xlsx", "matched_bank_rows": 0, "matched_ledger_rows": 0,
    }
    xlsx = build_excel_report(summary, bank, ledger, [match], [], [], bank_doc={"file_name": "bank.csv"}, ledger_doc={"file_name": "ledger.xlsx"})
    wb = load_workbook(BytesIO(xlsx), read_only=True)
    assert wb.sheetnames == [
        "Executive Summary", "Matching Pass Summary", "Match Register", "Match Line Details",
        "Bank Transactions", "ERP Transactions", "Review Queue", "Exceptions", "Ambiguous Candidates",
        "Unmatched Bank", "Unmatched ERP", "Pending Bank Approval", "Pending ERP Approval",
        "Extraction Audit", "Control Checks", "Review Log",
    ]
    assert wb["Match Register"].max_row == 2
    assert wb["Match Register"]["H2"].value == "Pending review"
    assert wb["Bank Transactions"].max_row == 2
    assert wb["ERP Transactions"].max_row == 2
    assert wb["Match Register"]["B2"].value == 2
    assert wb["Bank Transactions"]["Q2"].value == "2"
    assert wb["Review Log"].max_column == 6


def test_pending_match_suggestion_is_not_duplicated_as_an_exception():
    bank = pd.DataFrame([row("b1", "bank", 500)])
    ledger = pd.DataFrame([row("l1", "ledger", 500)])
    match = {
        "match_id": "M-1", "bank_ids": ["b1"], "ledger_ids": ["l1"],
        "match_type": "Exact", "confidence_score": 99, "status": "Pending review",
    }
    exceptions = build_exceptions(bank, ledger, [match])
    assert not any(x.get("source") == "MATCH REVIEW" for x in exceptions)


def test_excel_separates_pending_from_unallocated_and_keeps_reviewer_history():
    bank = pd.DataFrame([row("b-pending", "bank", 500), row("b-open", "bank", -75, ref="OPEN")])
    ledger = pd.DataFrame([row("l-pending", "ledger", 500), row("l-open", "ledger", -75, ref="OPEN")])
    match = {
        "match_id": "M-PENDING", "bank_ids": ["b-pending"], "ledger_ids": ["l-pending"],
        "match_type": "Exact", "confidence_score": 99, "confidence_category": "High confidence",
        "status": "Pending review", "evidence": {}, "reviewer_comment": "Awaiting invoice check",
    }
    summary = {"reporting_period": "October 2026", "reconciliation_status": "Finance review required"}
    review_log = [{"review_id": "R-00001", "reviewed_at_utc": "2026-10-01T00:00:00+00:00", "reviewer": "Alex Finance", "action": "Created test review", "item_id": "M-PENDING", "comment": "Review logged"}]
    xlsx = build_excel_report(summary, bank, ledger, [match], [], review_log)
    wb = load_workbook(BytesIO(xlsx), read_only=True)
    assert wb["Pending Bank Approval"].max_row == 2
    assert wb["Pending Bank Approval"]["A2"].value == "b-pending"
    assert wb["Unmatched Bank"].max_row == 2
    assert wb["Unmatched Bank"]["A2"].value == "b-open"
    assert wb["Review Log"]["C2"].value == "Alex Finance"


def test_pass_ambiguity_becomes_finance_exception_not_a_forced_match():
    bank = pd.DataFrame([row("b1", "bank", 500)])
    ledger = pd.DataFrame([row("l1", "ledger", 500), row("l2", "ledger", 500, ref="REF-2")])
    ambiguity = {
        "ambiguity_id": "AMB-P2-1",
        "match_pass": 2,
        "pass_label": "Pass 2 — Same amount and date; reference differs or is missing",
        "ambiguity_type": "Multiple possible one-to-one counterparts",
        "bank_ids": ["b1"],
        "ledger_ids": ["l1", "l2"],
        "candidate_pairs": [{"bank_id": "b1", "ledger_id": "l1"}, {"bank_id": "b1", "ledger_id": "l2"}],
        "candidate_count": 2,
        "explanation": "Two eligible ERP counterparts were found.",
    }
    exceptions = build_exceptions(bank, ledger, [], matching_ambiguities=[ambiguity])
    ambiguous = [e for e in exceptions if e["category"] == "Ambiguous matching candidates"]
    assert len(ambiguous) == 1
    assert ambiguous[0]["match_pass"] == 2
    # The two rows are represented by one ambiguity exception, not duplicate generic unmatched items.
    assert not any(e.get("transaction_id") == "b1" for e in exceptions)


def test_approved_manual_resolution_removes_ambiguity_exception():
    bank = pd.DataFrame([row("b1", "bank", 500)])
    ledger = pd.DataFrame([row("l1", "ledger", 500), row("l2", "ledger", 500, ref="REF-2")])
    ambiguity = {
        "ambiguity_id": "AMB-P2-1", "match_pass": 2, "bank_ids": ["b1"], "ledger_ids": ["l1", "l2"],
        "explanation": "Two candidates.",
    }
    approved_manual = {"match_id": "MANUAL-1", "bank_ids": ["b1"], "ledger_ids": ["l1"], "status": "Approved"}
    exceptions = build_exceptions(bank, ledger, [approved_manual], matching_ambiguities=[ambiguity])
    assert not any(e.get("exception_id") == "AMB-P2-1" for e in exceptions)
