"""Detailed Excel finance workpaper export.

The report preserves all uploaded transaction rows, presents suggested and
reviewed match groups, exposes exceptions and reviewer notes, and records the
AI document interpretation audit. Values are not altered or netted to force a
reconciliation. Numeric Excel cells are paired with exact decimal text fields.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
import json
from typing import Any

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

NAVY = "17324D"
TEAL = "087E8B"
PALE = "EAF3F6"
LIGHT = "F5F8FB"
MID = "DCE5ED"
TEXT = "1D2D3F"
GREEN = "E2F2E9"
AMBER = "FFF2DC"
RED = "FBE8E8"
WHITE = "FFFFFF"


def _safe_value(value: Any) -> Any:
    """Convert Python values safely for Excel and neutralize formula strings."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime, pd.Timestamp)):
        return value.to_pydatetime() if isinstance(value, pd.Timestamp) else value
    if isinstance(value, (dict, list, tuple, set)):
        value = json.dumps(value, default=str, ensure_ascii=False)
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, str) and value.startswith(("=", "+", "@")):
        return "'" + value
    return value


def _frame(records: list[dict[str, Any]], columns: list[str] | None = None) -> pd.DataFrame:
    rows = [{str(k): _safe_value(v) for k, v in row.items()} for row in records]
    return pd.DataFrame(rows, columns=columns) if columns else pd.DataFrame(rows)


def _amount_sum(rows: list[dict[str, Any]]) -> Decimal:
    return sum((x.get("signed_amount") for x in rows if isinstance(x.get("signed_amount"), Decimal)), Decimal("0.00"))


def _date_text(value: Any) -> str:
    if value is None or value == "":
        return ""
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _transaction_rows(frame: pd.DataFrame, source: str, matches: list[dict]) -> list[dict[str, Any]]:
    rows = frame.to_dict("records") if frame is not None and not frame.empty else []
    match_membership: dict[str, list[dict]] = {}
    for match in matches:
        for txn_id in match.get("bank_ids" if source == "BANK" else "ledger_ids", []):
            match_membership.setdefault(txn_id, []).append(match)

    output = []
    for row in rows:
        txn_id = row.get("transaction_id")
        linked = match_membership.get(txn_id, [])
        statuses = [m.get("status", "") for m in linked]
        if "Approved" in statuses:
            allocation = "Approved match"
        elif "Pending review" in statuses:
            allocation = "Suggested — pending finance review"
        elif "Rejected" in statuses:
            allocation = "Suggestion rejected — unmatched"
        else:
            allocation = "Unmatched — no candidate"

        original_data = row.get("original_data", {})
        output.append({
            "transaction_id": txn_id,
            "source": source,
            "transaction_date": _date_text(row.get("transaction_date")),
            "value_date": _date_text(row.get("value_date")),
            "description": row.get("description", ""),
            "reference_number": row.get("reference_number", ""),
            "debit": row.get("debit"),
            "debit_exact": str(row.get("debit")) if row.get("debit") is not None else "",
            "credit": row.get("credit"),
            "credit_exact": str(row.get("credit")) if row.get("credit") is not None else "",
            "signed_amount": row.get("signed_amount"),
            "signed_amount_exact": str(row.get("signed_amount")) if row.get("signed_amount") is not None else "",
            "currency": row.get("currency", ""),
            "transaction_type": row.get("transaction_type", ""),
            "allocation_status": allocation,
            "match_ids": ", ".join(m.get("match_id", "") for m in linked),
            "matching_pass": ", ".join(str(m.get("match_pass")) for m in linked if m.get("match_pass") is not None),
            "matching_rule": " | ".join(m.get("pass_label", "") for m in linked if m.get("pass_label")),
            "approval_method": " | ".join(m.get("approval_method", "") for m in linked if m.get("approval_method")),
            "duplicate_flag": bool(row.get("is_duplicate", False)),
            "extraction_warning": row.get("extraction_warning", ""),
            "source_file": row.get("source_file", ""),
            "source_row": row.get("source_row", ""),
            "original_source_fields_json": json.dumps(original_data, default=str, ensure_ascii=False),
        })
    return output


def _match_records(
    matches: list[dict], bank_rows: list[dict[str, Any]], ledger_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    bank_lookup = {r.get("transaction_id"): r for r in bank_rows}
    ledger_lookup = {r.get("transaction_id"): r for r in ledger_rows}
    register: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []

    for match in matches:
        b_ids = match.get("bank_ids", [])
        l_ids = match.get("ledger_ids", [])
        b_found = [bank_lookup[x] for x in b_ids if x in bank_lookup]
        l_found = [ledger_lookup[x] for x in l_ids if x in ledger_lookup]
        b_total = _amount_sum(b_found)
        l_total = _amount_sum(l_found)
        variance = b_total - l_total
        currencies = sorted({str(r.get("currency") or "") for r in b_found + l_found})
        register.append({
            "match_id": match.get("match_id", ""),
            "matching_pass": match.get("match_pass", ""),
            "pass_label": match.get("pass_label", ""),
            "approval_method": match.get("approval_method", ""),
            "auto_approved": bool(match.get("auto_approved", False)),
            "match_type": match.get("match_type", ""),
            "review_guidance": match.get("review_guidance", ""),
            "review_status": match.get("status", "Pending review"),
            "bank_transaction_count": len(b_found),
            "erp_transaction_count": len(l_found),
            "bank_transaction_ids": ", ".join(b_ids),
            "erp_transaction_ids": ", ".join(l_ids),
            "bank_group_total": b_total,
            "bank_group_total_exact": str(b_total),
            "erp_group_total": l_total,
            "erp_group_total_exact": str(l_total),
            "bank_minus_erp_variance": variance,
            "bank_minus_erp_variance_exact": str(variance),
            "currency_set": ", ".join(currencies),
            "matching_evidence_json": json.dumps(match.get("evidence", {}), default=str, ensure_ascii=False),
            "ai_explanation_advisory": match.get("ai_explanation", ""),
            "reviewer_comment": match.get("reviewer_comment", ""),
            "reviewed_at_utc": match.get("reviewed_at_utc", ""),
        })
        for source, ids, lookup in (("BANK", b_ids, bank_lookup), ("ERP", l_ids, ledger_lookup)):
            for txn_id in ids:
                row = lookup.get(txn_id)
                if not row:
                    continue
                lines.append({
                    "match_id": match.get("match_id", ""),
                    "match_status": match.get("status", ""),
                    "match_type": match.get("match_type", ""),
                    "matching_pass": match.get("match_pass", ""),
                    "pass_label": match.get("pass_label", ""),
                    "source": source,
                    "transaction_id": txn_id,
                    "transaction_date": _date_text(row.get("transaction_date")),
                    "description": row.get("description", ""),
                    "reference_number": row.get("reference_number", ""),
                    "debit": row.get("debit"),
                    "debit_exact": str(row.get("debit")) if row.get("debit") is not None else "",
                    "credit": row.get("credit"),
                    "credit_exact": str(row.get("credit")) if row.get("credit") is not None else "",
                    "signed_amount": row.get("signed_amount"),
                    "signed_amount_exact": str(row.get("signed_amount")) if row.get("signed_amount") is not None else "",
                    "currency": row.get("currency", ""),
                    "source_file": row.get("source_file", ""),
                    "source_row": row.get("source_row", ""),
                })
    return register, lines


def _audit_records(bank_doc: dict | None, ledger_doc: dict | None) -> list[dict[str, Any]]:
    output = []
    for label, doc in (("BANK", bank_doc or {}), ("ERP", ledger_doc or {})):
        mapping = doc.get("mapping", {}) or {}
        output.append({
            "source": label,
            "file_name": doc.get("file_name", ""),
            "extraction_method": doc.get("extraction_method", ""),
            "selected_worksheet": doc.get("selected_sheet", ""),
            "ai_mapping_source": doc.get("mapping_source", ""),
            "ai_interpretation_score_not_probability": doc.get("mapping_confidence", ""),
            "currency_inferred": doc.get("currency", ""),
            "transaction_rows_extracted": doc.get("row_count", 0),
            "valid_date_rate_percent": doc.get("valid_date_rate", 0),
            "valid_amount_rate_percent": doc.get("valid_amount_rate", 0),
            "column_interpretation_json": json.dumps(mapping, default=str, ensure_ascii=False),
            "interpretation_reasoning": doc.get("mapping_reasoning", ""),
            "warnings": " | ".join(doc.get("warnings", []) or []),
        })
    return output


def _control_checks(
    summary: dict,
    bank_frame: pd.DataFrame,
    ledger_frame: pd.DataFrame,
    matches: list[dict],
    exceptions: list[dict],
) -> list[dict[str, Any]]:
    approved = [m for m in matches if m.get("status") == "Approved"]
    approved_bank = [x for m in approved for x in m.get("bank_ids", [])]
    approved_ledger = [x for m in approved for x in m.get("ledger_ids", [])]
    duplicate_bank = int(bank_frame["is_duplicate"].fillna(False).sum()) if not bank_frame.empty and "is_duplicate" in bank_frame else 0
    duplicate_ledger = int(ledger_frame["is_duplicate"].fillna(False).sum()) if not ledger_frame.empty and "is_duplicate" in ledger_frame else 0
    invalid_bank_amount = int(bank_frame["signed_amount"].isna().sum()) if not bank_frame.empty else 0
    invalid_ledger_amount = int(ledger_frame["signed_amount"].isna().sum()) if not ledger_frame.empty else 0
    invalid_bank_date = int(bank_frame["transaction_date"].isna().sum()) if not bank_frame.empty else 0
    invalid_ledger_date = int(ledger_frame["transaction_date"].isna().sum()) if not ledger_frame.empty else 0
    checks = [
        ("Bank transaction rows extracted", len(bank_frame), "Count of all retained bank rows"),
        ("ERP transaction rows extracted", len(ledger_frame), "Count of all retained ledger rows"),
        ("Approved match groups", len(approved), "Includes strict Pass 1 auto-approvals and finance approvals"),
        ("Automatic strict Pass 1 groups", sum(1 for m in approved if m.get("auto_approved")), "Unique same amount, reference, date and currency"),
        ("Pass 2–4 finance-review groups", sum(1 for m in matches if m.get("status") == "Pending review"), "Lower-confidence rules; approval required"),
        ("Approved bank transaction allocations", len(approved_bank), "Unique IDs expected; duplicates are a control failure"),
        ("Approved ERP transaction allocations", len(approved_ledger), "Unique IDs expected; duplicates are a control failure"),
        ("Duplicate bank rows flagged", duplicate_bank, "Flagged, not deleted"),
        ("Duplicate ERP rows flagged", duplicate_ledger, "Flagged, not deleted"),
        ("Bank rows with invalid/missing amount", invalid_bank_amount, "Retained and excluded from amount matching"),
        ("ERP rows with invalid/missing amount", invalid_ledger_amount, "Retained and excluded from amount matching"),
        ("Bank rows with invalid/missing date", invalid_bank_date, "Retained and flagged"),
        ("ERP rows with invalid/missing date", invalid_ledger_date, "Retained and flagged"),
        ("Open exceptions", sum(1 for e in exceptions if e.get("review_status") not in {"Resolved", "Not applicable"}), "Includes items awaiting reviewer action"),
        ("Potential double allocation — bank", len(approved_bank) - len(set(approved_bank)), "Must be zero"),
        ("Potential double allocation — ERP", len(approved_ledger) - len(set(approved_ledger)), "Must be zero"),
        ("Approved row coverage (%)", summary.get("approved_row_completion_percent", 0), "Approved rows divided by all bank and ledger rows"),
    ]
    return [{"control": a, "result": b, "interpretation": c} for a, b, c in checks]


def _unmatched_records(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r.get("allocation_status") in {"Unmatched — no candidate", "Suggestion rejected — unmatched"}]


def _pending_records(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r.get("allocation_status") == "Suggested — pending finance review"]


def _review_queue(matches: list[dict], exceptions: list[dict]) -> list[dict[str, Any]]:
    records = []
    for m in matches:
        if m.get("status") == "Pending review":
            records.append({
                "queue_item_id": m.get("match_id"), "item_type": "Suggested match",
                "priority": m.get("pass_label", "Review candidate"), "summary": f"Pass {m.get('match_pass', 'Manual')} · {m.get('match_type')} · {m.get('review_guidance', 'Finance review')}",
                "detail": f"Bank IDs: {', '.join(m.get('bank_ids', []))}; ERP IDs: {', '.join(m.get('ledger_ids', []))}",
                "review_status": m.get("status"), "reviewer_comment": m.get("reviewer_comment", ""),
            })
    for e in exceptions:
        if e.get("review_status") not in {"Resolved", "Not applicable"}:
            records.append({
                "queue_item_id": e.get("exception_id"), "item_type": "Exception",
                "priority": e.get("category"), "summary": e.get("description", ""),
                "detail": e.get("suggested_explanation", ""), "review_status": e.get("review_status", "Pending"),
                "reviewer_comment": e.get("reviewer_comment", ""),
            })
    return records


def _write_sheet(writer: pd.ExcelWriter, name: str, records: list[dict], columns: list[str] | None = None) -> None:
    df = _frame(records, columns)
    if df.empty and columns:
        df = pd.DataFrame(columns=columns)
    elif df.empty:
        df = pd.DataFrame({"Information": ["No records in this section."]})
    df.to_excel(writer, index=False, sheet_name=name)


def build_excel_report(
    summary: dict,
    bank_transactions: pd.DataFrame,
    ledger_transactions: pd.DataFrame,
    matches: list[dict],
    exceptions: list[dict],
    review_log: list[dict],
    bank_doc: dict | None = None,
    ledger_doc: dict | None = None,
    matching_ambiguities: list[dict] | None = None,
    pass_summary: list[dict] | None = None,
) -> bytes:
    """Build a detailed, review-ready Excel workpaper containing every source row."""
    bank_rows = bank_transactions.to_dict("records") if bank_transactions is not None and not bank_transactions.empty else []
    ledger_rows = ledger_transactions.to_dict("records") if ledger_transactions is not None and not ledger_transactions.empty else []
    bank_export = _transaction_rows(bank_transactions, "BANK", matches)
    ledger_export = _transaction_rows(ledger_transactions, "ERP", matches)
    match_register, match_lines = _match_records(matches, bank_rows, ledger_rows)
    audit_rows = _audit_records(bank_doc, ledger_doc)
    controls = _control_checks(summary, bank_transactions, ledger_transactions, matches, exceptions)
    matching_ambiguities = matching_ambiguities or []
    pass_summary = pass_summary or []
    ambiguity_rows = []
    for item in matching_ambiguities:
        ambiguity_rows.append({
            "ambiguity_id": item.get("ambiguity_id", ""),
            "matching_pass": item.get("match_pass", ""),
            "pass_label": item.get("pass_label", ""),
            "ambiguity_type": item.get("ambiguity_type", ""),
            "bank_transaction_ids": ", ".join(item.get("bank_ids", [])),
            "erp_transaction_ids": ", ".join(item.get("ledger_ids", [])),
            "candidate_count": item.get("candidate_count", 0),
            "candidate_details_json": json.dumps(item.get("candidate_pairs", item.get("candidate_groups", [])), default=str, ensure_ascii=False),
            "explanation": item.get("explanation", ""),
        })
    review_queue = _review_queue(matches, exceptions)

    def _sum_source_field(frame: pd.DataFrame, column: str) -> Decimal:
        if frame is None or frame.empty or column not in frame.columns:
            return Decimal("0.00")
        return sum((x for x in frame[column].tolist() if isinstance(x, Decimal)), Decimal("0.00"))

    overview_rows = [
        {"Metric": "Reconciliation status", "Value": summary.get("reconciliation_status", "Review required"), "Notes": "Unique strict Pass 1 matches are auto-approved; Passes 2–4 count only after finance approval."},
        {"Metric": "Reporting period", "Value": summary.get("reporting_period", ""), "Notes": "Derived from the transaction dates extracted from both uploads."},
        {"Metric": "Bank source file", "Value": summary.get("bank_file", ""), "Notes": "Original upload name."},
        {"Metric": "ERP source file", "Value": summary.get("ledger_file", ""), "Notes": "Original upload name."},
        {"Metric": "Bank transaction rows", "Value": summary.get("bank_transaction_count", 0), "Notes": "All extracted rows retained."},
        {"Metric": "ERP transaction rows", "Value": summary.get("ledger_transaction_count", 0), "Notes": "All extracted rows retained."},
        {"Metric": "Pass 1 auto-approved groups", "Value": summary.get("auto_approved_pass1_groups", 0), "Notes": "Unique same amount, same reference, same date and same currency."},
        {"Metric": "Pass 2–4 suggestions", "Value": summary.get("suggested_match_groups", 0), "Notes": "Awaiting finance approval; each group carries its pass tag."},
        {"Metric": "Ambiguous pass candidates", "Value": summary.get("matching_ambiguities", len(matching_ambiguities)), "Notes": "Withheld from weaker passes and routed to investigation."},
        {"Metric": "Approved match groups", "Value": summary.get("approved_match_groups", 0), "Notes": "Includes strict Pass 1 automatic approvals and finance approvals."},
        {"Metric": "Rejected match groups", "Value": summary.get("rejected_match_groups", 0), "Notes": "Suggestions rejected by a finance reviewer."},
        {"Metric": "Matched bank rows", "Value": summary.get("matched_bank_rows", 0), "Notes": "Rows allocated to approved match groups."},
        {"Metric": "Matched ERP rows", "Value": summary.get("matched_ledger_rows", 0), "Notes": "Rows allocated to approved match groups."},
        {"Metric": "Bank rows in pending match groups", "Value": summary.get("pending_bank_rows", 0), "Notes": "Suggested matches waiting for finance decision."},
        {"Metric": "ERP rows in pending match groups", "Value": summary.get("pending_ledger_rows", 0), "Notes": "Suggested matches waiting for finance decision."},
        {"Metric": "Unallocated bank rows", "Value": summary.get("unmatched_bank_rows", 0), "Notes": "Not in an approved or pending suggestion group."},
        {"Metric": "Unallocated ERP rows", "Value": summary.get("unmatched_ledger_rows", 0), "Notes": "Not in an approved or pending suggestion group."},
        {"Metric": "Open exceptions", "Value": summary.get("open_exceptions", 0), "Notes": "Exceptions not marked resolved/not applicable."},
        {"Metric": "Unmatched bank net activity", "Value": summary.get("unmatched_bank_net_amount", ""), "Notes": "Signed cash-flow convention: positive increases cash."},
        {"Metric": "Unmatched ERP net activity", "Value": summary.get("unmatched_ledger_net_amount", ""), "Notes": "Signed cash-flow convention: positive increases cash."},
        {"Metric": "Bank total net activity", "Value": summary.get("bank_net_activity", ""), "Notes": "Not an opening/closing balance."},
        {"Metric": "ERP total net activity", "Value": summary.get("ledger_net_activity", ""), "Notes": "Not an opening/closing balance."},
        {"Metric": "Bank debit / withdrawal total", "Value": str(_sum_source_field(bank_transactions, "debit")), "Notes": "Debit column total as extracted from the bank statement."},
        {"Metric": "Bank credit / deposit total", "Value": str(_sum_source_field(bank_transactions, "credit")), "Notes": "Credit column total as extracted from the bank statement."},
        {"Metric": "ERP debit total", "Value": str(_sum_source_field(ledger_transactions, "debit")), "Notes": "Debit column total as extracted from the ERP ledger."},
        {"Metric": "ERP credit total", "Value": str(_sum_source_field(ledger_transactions, "credit")), "Notes": "Credit column total as extracted from the ERP ledger."},
        {"Metric": "Approved transaction-row coverage", "Value": f"{summary.get('approved_row_completion_percent', 0)}%", "Notes": "Strict Pass 1 auto-approved rows plus finance-approved rows / total source rows."},
        {"Metric": "Report generated (UTC)", "Value": summary.get("generated_at_utc", ""), "Notes": "Session timestamp."},
        {"Metric": "Important limitation", "Value": "Session-based MVP", "Notes": "Export and retain this workbook. Review history is not stored in a persistent database."},
    ]

    bank_columns = ["transaction_id", "source", "transaction_date", "value_date", "description", "reference_number", "debit", "debit_exact", "credit", "credit_exact", "signed_amount", "signed_amount_exact", "currency", "transaction_type", "allocation_status", "match_ids", "matching_pass", "matching_rule", "approval_method", "duplicate_flag", "extraction_warning", "source_file", "source_row", "original_source_fields_json"]
    match_columns = ["match_id", "matching_pass", "pass_label", "approval_method", "auto_approved", "match_type", "review_guidance", "review_status", "bank_transaction_count", "erp_transaction_count", "bank_transaction_ids", "erp_transaction_ids", "bank_group_total", "bank_group_total_exact", "erp_group_total", "erp_group_total_exact", "bank_minus_erp_variance", "bank_minus_erp_variance_exact", "currency_set", "matching_evidence_json", "ai_explanation_advisory", "reviewer_comment", "reviewed_at_utc"]
    line_columns = ["match_id", "match_status", "match_type", "matching_pass", "pass_label", "source", "transaction_id", "transaction_date", "description", "reference_number", "debit", "debit_exact", "credit", "credit_exact", "signed_amount", "signed_amount_exact", "currency", "source_file", "source_row"]

    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        _write_sheet(writer, "Executive Summary", overview_rows)
        _write_sheet(writer, "Matching Pass Summary", pass_summary, ["pass_number", "pass_label", "match_groups", "auto_approved", "pending_finance_review", "ambiguous_items"])
        _write_sheet(writer, "Match Register", match_register, match_columns)
        _write_sheet(writer, "Match Line Details", match_lines, line_columns)
        _write_sheet(writer, "Bank Transactions", bank_export, bank_columns)
        _write_sheet(writer, "ERP Transactions", ledger_export, bank_columns)
        _write_sheet(writer, "Review Queue", review_queue, ["queue_item_id", "item_type", "priority", "summary", "detail", "review_status", "reviewer_comment"])
        _write_sheet(writer, "Exceptions", exceptions)
        _write_sheet(writer, "Ambiguous Candidates", ambiguity_rows, ["ambiguity_id", "matching_pass", "pass_label", "ambiguity_type", "bank_transaction_ids", "erp_transaction_ids", "candidate_count", "candidate_details_json", "explanation"])
        _write_sheet(writer, "Unmatched Bank", _unmatched_records(bank_export), bank_columns)
        _write_sheet(writer, "Unmatched ERP", _unmatched_records(ledger_export), bank_columns)
        _write_sheet(writer, "Pending Bank Approval", _pending_records(bank_export), bank_columns)
        _write_sheet(writer, "Pending ERP Approval", _pending_records(ledger_export), bank_columns)
        _write_sheet(writer, "Extraction Audit", audit_rows)
        _write_sheet(writer, "Control Checks", controls)
        _write_sheet(writer, "Review Log", review_log, ["review_id", "reviewed_at_utc", "reviewer", "action", "item_id", "comment"])

        wb = writer.book
        for ws in wb.worksheets:
            ws.sheet_view.showGridLines = False
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.page_setup.fitToWidth = 1
            ws.page_setup.fitToHeight = 0
            ws.sheet_view.zoomScale = 90
            ws.row_dimensions[1].height = 30
            for cell in ws[1]:
                cell.fill = PatternFill("solid", fgColor=NAVY)
                cell.font = Font(name="Aptos", size=10, bold=True, color=WHITE)
                cell.alignment = Alignment(vertical="center", wrap_text=True)
                cell.border = Border(bottom=Side(style="medium", color=TEAL))

            # Readable widths based on header and representative body rows.
            for col_idx in range(1, ws.max_column + 1):
                letter = get_column_letter(col_idx)
                values = [str(ws.cell(row=r, column=col_idx).value or "") for r in range(1, min(ws.max_row, 150) + 1)]
                max_len = max((len(v) for v in values), default=12)
                header = str(ws.cell(1, col_idx).value or "")
                width = min(max(max_len + 2, len(header) + 2, 12), 48)
                if any(x in header.lower() for x in ("description", "detail", "reasoning", "warning", "comment", "json", "notes")):
                    width = 48
                if "date" in header.lower() or "timestamp" in header.lower():
                    width = max(width, 20)
                ws.column_dimensions[letter].width = width

            # Body styling and number formats.
            for row_num in range(2, ws.max_row + 1):
                if row_num % 2 == 0:
                    for cell in ws[row_num]:
                        cell.fill = PatternFill("solid", fgColor=LIGHT)
                for cell in ws[row_num]:
                    cell.font = Font(name="Aptos", size=9, color=TEXT)
                    cell.alignment = Alignment(vertical="top", wrap_text=cell.column in {4, 5, 16, 17, 18, 19})
                    if isinstance(cell.value, (float, int)) and not isinstance(cell.value, bool):
                        cell.number_format = '#,##0.00;[Red](#,##0.00);-'

            # Highlight review states when present.
            header_map = {str(c.value): c.column for c in ws[1]}
            status_col = next((header_map[k] for k in ("review_status", "review_status", "allocation_status") if k in header_map), None)
            if status_col:
                for row_num in range(2, ws.max_row + 1):
                    cell = ws.cell(row_num, status_col)
                    text = str(cell.value or "").lower()
                    if "approved" in text or "resolved" in text:
                        cell.fill = PatternFill("solid", fgColor=GREEN)
                    elif "pending" in text or "suggested" in text or "escalated" in text:
                        cell.fill = PatternFill("solid", fgColor=AMBER)
                    elif "rejected" in text or "unmatched" in text:
                        cell.fill = PatternFill("solid", fgColor=RED)
                    cell.font = Font(name="Aptos", size=9, bold=True, color=TEXT)

        # Workbook title and metadata for corporate workpaper use.
        wb.properties.title = "Bank Reconciliation — Finance Workpaper"
        wb.properties.subject = "AI-assisted transaction reconciliation with finance review controls"
        wb.properties.creator = "Fincept"
        wb.properties.description = "Detailed reconciliation report. Suggested matches are not approvals."
        if "Executive Summary" in wb.sheetnames:
            wb["Executive Summary"].sheet_properties.tabColor = TEAL
        for name in ("Review Queue", "Exceptions"):
            if name in wb.sheetnames:
                wb[name].sheet_properties.tabColor = "D69B35"
        for name in ("Bank Transactions", "ERP Transactions", "Match Register", "Match Line Details"):
            if name in wb.sheetnames:
                wb[name].sheet_properties.tabColor = NAVY

    return buffer.getvalue()
