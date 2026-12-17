"""Modern, upload-first bank reconciliation workspace for Streamlit Cloud.

Only required user inputs: a bank statement and an ERP/general-ledger file.
The document pipeline uses Groq to interpret unfamiliar structures; Python
performs deterministic financial parsing, matching validation and reporting.
All candidate matches remain pending until reviewed by a finance user.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from typing import Any

import pandas as pd
import streamlit as st

from ai_engine import is_configured
from document_pipeline import process_document_bytes, apply_shared_currency
from data_cleaning import display_transactions
from exception_manager import build_exceptions
from reconciliation import reconcile, validate_match_group
from report_export import build_excel_report

st.set_page_config(
    page_title="LedgerMatch | Bank Reconciliation",
    page_icon="⇄",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ----------------------------- visual system ------------------------------
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
    :root { --ink:#172B4D; --muted:#66758A; --line:#E5EAF1; --paper:#F6F8FB;
            --navy:#12263F; --teal:#087E8B; --teal-soft:#E8F5F5; --amber:#B76A12;
            --red:#B93838; --green:#147D58; }
    html, body, [class*="css"] { font-family:'DM Sans',sans-serif; }
    .stApp { background:var(--paper); color:var(--ink); }
    [data-testid="stHeader"] { background:transparent; }
    [data-testid="stToolbar"] { right:1.5rem; }
    [data-testid="stSidebar"] { display:none; }
    .block-container { max-width:1440px; padding-top:1.7rem; padding-bottom:3rem; }
    h1,h2,h3 { font-family:'Manrope',sans-serif !important; color:var(--ink); letter-spacing:-.025em; }
    h1 { font-size:2rem !important; font-weight:800 !important; }
    h2 { font-size:1.25rem !important; font-weight:800 !important; }
    h3 { font-size:1.02rem !important; font-weight:700 !important; }
    p, label, li { color:var(--ink); }
    .app-topbar { display:flex; justify-content:space-between; align-items:center; gap:16px;
      padding:4px 0 20px; border-bottom:1px solid var(--line); margin-bottom:25px; }
    .brand { display:flex; align-items:center; gap:12px; }
    .brand-mark { width:42px; height:42px; border-radius:13px; display:flex; align-items:center;
      justify-content:center; background:linear-gradient(145deg,#12324F,#087E8B); color:white;
      font-size:23px; font-weight:800; box-shadow:0 7px 18px rgba(8,126,139,.20); }
    .brand-name { font:800 17px 'Manrope',sans-serif; color:var(--ink); line-height:1.1; }
    .brand-sub { font-size:11px; color:var(--muted); margin-top:3px; letter-spacing:.06em; text-transform:uppercase; }
    .top-status { border:1px solid var(--line); padding:7px 11px; border-radius:99px; background:white;
      font-size:12px; color:var(--muted); white-space:nowrap; }
    .hero { margin:5px 0 22px; }
    .eyebrow { text-transform:uppercase; letter-spacing:.13em; font-size:10px; color:var(--teal);
      font-weight:800; margin-bottom:7px; }
    .hero-title { font:800 29px 'Manrope',sans-serif; letter-spacing:-.04em; color:var(--ink); }
    .hero-copy { color:var(--muted); font-size:14px; margin-top:7px; max-width:760px; line-height:1.55; }
    [data-testid="stVerticalBlockBorderWrapper"] { background:white; border:1px solid var(--line);
      border-radius:17px; box-shadow:0 5px 20px rgba(18,38,63,.035); }
    .upload-heading { display:flex; align-items:center; gap:10px; font:700 15px 'Manrope',sans-serif;
      color:var(--ink); margin-bottom:6px; }
    .upload-icon { width:35px; height:35px; border-radius:11px; background:var(--teal-soft); color:var(--teal);
      display:flex; align-items:center; justify-content:center; font-size:18px; }
    .upload-hint { color:var(--muted); font-size:12px; margin-bottom:10px; }
    [data-testid="stFileUploader"] { border:1px dashed #B9C7D6; border-radius:12px; background:#FBFCFE; padding:7px; }
    [data-testid="stFileUploader"] section { padding:8px; }
    [data-testid="stFileUploader"] button { border-radius:8px; }
    .run-wrap { background:white; border:1px solid var(--line); border-radius:16px; padding:15px 18px;
      margin:15px 0 24px; box-shadow:0 5px 20px rgba(18,38,63,.035); }
    .privacy-copy { font-size:11px; color:var(--muted); line-height:1.45; margin-top:8px; }
    .section-kicker { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.1em; font-weight:800; }
    .metric-card { background:white; border:1px solid var(--line); border-radius:15px; padding:14px 16px;
      min-height:103px; box-shadow:0 4px 16px rgba(18,38,63,.025); }
    .metric-label { font-size:11px; color:var(--muted); font-weight:700; text-transform:uppercase; letter-spacing:.06em; }
    .metric-value { font:800 25px 'Manrope',sans-serif; color:var(--ink); margin-top:6px; }
    .metric-note { color:var(--muted); font-size:11px; margin-top:2px; }
    .status-strip { border:1px solid #D7E9E8; background:#F0F8F7; border-radius:13px; padding:12px 15px;
      color:#145B5F; font-size:13px; }
    .subtle-card { background:white; border:1px solid var(--line); border-radius:15px; padding:15px 17px; }
    .pill { display:inline-block; border-radius:99px; padding:4px 9px; font-size:10px; font-weight:800;
      background:#EDF2F7; color:#3F536B; }
    .pill-green { background:#E7F5EF; color:#13734F; }
    .pill-amber { background:#FFF3E3; color:#9D5A0D; }
    .pill-red { background:#FCECEC; color:#A33131; }
    .stButton > button, .stDownloadButton > button { border-radius:10px; font-weight:700; min-height:42px;
      border:1px solid #DCE4ED; }
    .stButton > button[kind="primary"] { background:var(--navy); border-color:var(--navy); color:white; }
    .stButton > button[kind="primary"]:hover { background:#1B3A5B; border-color:#1B3A5B; }
    .stDownloadButton > button { background:var(--teal); border-color:var(--teal); color:white; }
    [data-testid="stTabs"] [role="tab"] { border-radius:9px 9px 0 0; font-weight:700; color:var(--muted); }
    [data-testid="stTabs"] [aria-selected="true"] { color:var(--teal) !important; }
    [data-testid="stExpander"] { border:1px solid var(--line); border-radius:12px; background:white; }
    [data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:11px; overflow:hidden; }
    div[data-testid="stAlert"] { border-radius:11px; }
    .review-label { font-size:11px; color:var(--muted); text-transform:uppercase; font-weight:800; letter-spacing:.08em; }
    .footer-note { border-top:1px solid var(--line); margin-top:35px; padding-top:14px; color:var(--muted); font-size:11px; }
    @media (max-width:700px) { .hero-title{font-size:23px;} .block-container{padding:1rem .8rem 2rem;} .top-status{display:none;} }
    </style>
    """,
    unsafe_allow_html=True,
)


def _init_state() -> None:
    defaults = {
        "bank_doc": None,
        "ledger_doc": None,
        "bank_transactions": pd.DataFrame(),
        "ledger_transactions": pd.DataFrame(),
        "matches": [],
        "exceptions": [],
        "review_log": [],
        "processing_complete": False,
        "upload_fingerprint": None,
        "run_timestamp": None,
        "reviewer_name": "Finance Reviewer",
        "active_report": None,
        "manual_match_counter": 0,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


_init_state()


def _fingerprint(bank_file, ledger_file) -> str | None:
    if bank_file is None or ledger_file is None:
        return None
    digest = hashlib.sha256()
    digest.update(bank_file.name.encode("utf-8"))
    digest.update(bank_file.getvalue())
    digest.update(ledger_file.name.encode("utf-8"))
    digest.update(ledger_file.getvalue())
    return digest.hexdigest()


def _fmt_amount(value: Any, currency: str = "") -> str:
    if value is None:
        return "—"
    try:
        amount = Decimal(str(value))
        prefix = f"{currency} " if currency and currency != "UNSPECIFIED" else ""
        return f"{prefix}{amount:,.2f}"
    except Exception:
        return str(value)


def _date_range(bank: pd.DataFrame, ledger: pd.DataFrame) -> str:
    values = []
    for frame in (bank, ledger):
        if not frame.empty and "transaction_date" in frame:
            values.extend([x for x in frame["transaction_date"].tolist() if x is not None and not pd.isna(x)])
    if not values:
        return "Not determined"
    low, high = min(values), max(values)
    if low == high:
        return low.strftime("%d %b %Y")
    return f"{low.strftime('%d %b %Y')} – {high.strftime('%d %b %Y')}"


def _id_sets() -> dict[str, set[str]]:
    bank_approved, ledger_approved = set(), set()
    bank_pending, ledger_pending = set(), set()
    bank_rejected, ledger_rejected = set(), set()
    for item in st.session_state.matches:
        status = item.get("status")
        if status == "Approved":
            bank_approved.update(item.get("bank_ids", []))
            ledger_approved.update(item.get("ledger_ids", []))
        elif status == "Pending review":
            bank_pending.update(item.get("bank_ids", []))
            ledger_pending.update(item.get("ledger_ids", []))
        elif status == "Rejected":
            bank_rejected.update(item.get("bank_ids", []))
            ledger_rejected.update(item.get("ledger_ids", []))
    return {
        "bank_approved": bank_approved, "ledger_approved": ledger_approved,
        "bank_pending": bank_pending, "ledger_pending": ledger_pending,
        "bank_rejected": bank_rejected, "ledger_rejected": ledger_rejected,
    }


def _summary() -> dict[str, Any]:
    bank = st.session_state.bank_transactions
    ledger = st.session_state.ledger_transactions
    ids = _id_sets()
    approved_groups = [m for m in st.session_state.matches if m.get("status") == "Approved"]
    pending_groups = [m for m in st.session_state.matches if m.get("status") == "Pending review"]
    rejected_groups = [m for m in st.session_state.matches if m.get("status") == "Rejected"]
    total_rows = len(bank) + len(ledger)
    approved_rows = len(ids["bank_approved"]) + len(ids["ledger_approved"])
    pending_bank = bank[bank.transaction_id.isin(ids["bank_pending"])] if not bank.empty else bank
    pending_ledger = ledger[ledger.transaction_id.isin(ids["ledger_pending"])] if not ledger.empty else ledger
    allocated_or_pending_bank = ids["bank_approved"] | ids["bank_pending"]
    allocated_or_pending_ledger = ids["ledger_approved"] | ids["ledger_pending"]
    unmatched_bank = bank[~bank.transaction_id.isin(allocated_or_pending_bank)] if not bank.empty else bank
    unmatched_ledger = ledger[~ledger.transaction_id.isin(allocated_or_pending_ledger)] if not ledger.empty else ledger
    open_exceptions = sum(1 for e in st.session_state.exceptions if e.get("review_status") not in {"Resolved", "Not applicable"})
    completion = round(approved_rows / total_rows * 100, 1) if total_rows else 0.0

    def sum_decimal(frame: pd.DataFrame) -> Decimal:
        if frame.empty:
            return Decimal("0.00")
        return sum((x for x in frame["signed_amount"] if isinstance(x, Decimal)), Decimal("0.00"))

    if total_rows and len(approved_rows_ids := (ids["bank_approved"] | ids["ledger_approved"])) == total_rows and open_exceptions == 0:
        status = "Reconciled"
    elif total_rows and len(approved_rows_ids) == total_rows and open_exceptions > 0:
        status = "Matches approved — exceptions open"
    elif approved_groups:
        status = "Partially reconciled"
    else:
        status = "Finance review required"

    return {
        "reporting_period": _date_range(bank, ledger),
        "bank_file": (st.session_state.bank_doc or {}).get("file_name", ""),
        "ledger_file": (st.session_state.ledger_doc or {}).get("file_name", ""),
        "bank_transaction_count": len(bank),
        "ledger_transaction_count": len(ledger),
        "suggested_match_groups": len(pending_groups),
        "approved_match_groups": len(approved_groups),
        "rejected_match_groups": len(rejected_groups),
        "matched_bank_rows": len(ids["bank_approved"]),
        "matched_ledger_rows": len(ids["ledger_approved"]),
        "pending_review_groups": len(pending_groups),
        "pending_bank_rows": len(pending_bank),
        "pending_ledger_rows": len(pending_ledger),
        "open_exceptions": open_exceptions,
        "unmatched_bank_rows": len(unmatched_bank),
        "unmatched_ledger_rows": len(unmatched_ledger),
        "unmatched_bank_net_amount": str(sum_decimal(unmatched_bank)),
        "unmatched_ledger_net_amount": str(sum_decimal(unmatched_ledger)),
        "bank_net_activity": str(sum_decimal(bank)),
        "ledger_net_activity": str(sum_decimal(ledger)),
        "approved_row_completion_percent": completion,
        "reconciliation_status": status,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def _log(action: str, item_id: str, comment: str = "", reviewer: str | None = None) -> None:
    reviewer = reviewer or st.session_state.get("reviewer_name", "Finance Reviewer")
    st.session_state.review_log.append({
        "review_id": f"R-{len(st.session_state.review_log)+1:05d}",
        "reviewed_at_utc": datetime.now(timezone.utc).isoformat(),
        "reviewer": reviewer or "Finance Reviewer",
        "action": action,
        "item_id": item_id,
        "comment": comment,
    })


def _refresh_exceptions() -> None:
    old = {e.get("exception_id"): e for e in st.session_state.exceptions}
    rebuilt = build_exceptions(
        st.session_state.bank_transactions,
        st.session_state.ledger_transactions,
        st.session_state.matches,
        date_tolerance_days=3,
    )
    for item in rebuilt:
        previous = old.get(item.get("exception_id"), {})
        item["review_status"] = previous.get("review_status", item.get("review_status", "Pending"))
        item["reviewer_comment"] = previous.get("reviewer_comment", "")
    st.session_state.exceptions = rebuilt


def _approve_match(index: int, comment: str) -> tuple[bool, str]:
    match = st.session_state.matches[index]
    bank = st.session_state.bank_transactions
    ledger = st.session_state.ledger_transactions
    bank_lookup = {r["transaction_id"]: r for r in bank.to_dict("records")}
    ledger_lookup = {r["transaction_id"]: r for r in ledger.to_dict("records")}
    bank_rows = [bank_lookup[x] for x in match.get("bank_ids", []) if x in bank_lookup]
    ledger_rows = [ledger_lookup[x] for x in match.get("ledger_ids", []) if x in ledger_lookup]

    for j, other in enumerate(st.session_state.matches):
        if j == index or other.get("status") != "Approved":
            continue
        if set(match.get("bank_ids", [])) & set(other.get("bank_ids", [])):
            return False, "A bank transaction is already approved in another match group."
        if set(match.get("ledger_ids", [])) & set(other.get("ledger_ids", [])):
            return False, "An ERP transaction is already approved in another match group."

    valid, message = validate_match_group(bank_rows, ledger_rows)
    if not valid:
        return False, message
    match["status"] = "Approved"
    match["reviewer_comment"] = comment.strip()
    match["reviewed_at_utc"] = datetime.now(timezone.utc).isoformat()
    _log("Approved match", match.get("match_id", ""), comment)
    _refresh_exceptions()
    return True, message


def _reject_match(index: int, comment: str) -> None:
    match = st.session_state.matches[index]
    match["status"] = "Rejected"
    match["reviewer_comment"] = comment.strip()
    match["reviewed_at_utc"] = datetime.now(timezone.utc).isoformat()
    _log("Rejected match suggestion", match.get("match_id", ""), comment)
    _refresh_exceptions()


def _update_exception(index: int, status: str, comment: str) -> None:
    item = st.session_state.exceptions[index]
    item["review_status"] = status
    item["reviewer_comment"] = comment.strip()
    item["reviewed_at_utc"] = datetime.now(timezone.utc).isoformat()
    _log(f"Exception marked {status.lower()}", item.get("exception_id", ""), comment)


def _render_metric(label: str, value: Any, note: str = "") -> None:
    st.markdown(
        f'<div class="metric-card"><div class="metric-label">{label}</div>'
        f'<div class="metric-value">{value}</div><div class="metric-note">{note}</div></div>',
        unsafe_allow_html=True,
    )


def _format_txn_frame(frame: pd.DataFrame) -> pd.DataFrame:
    shown = display_transactions(frame)
    if shown.empty:
        return shown
    column_order = [c for c in [
        "transaction_date", "description", "reference_number", "debit", "credit",
        "signed_amount", "currency", "transaction_id", "source_row", "source_file", "extraction_warning",
    ] if c in shown.columns]
    return shown[column_order]


def _match_line_frame(match: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    bank = st.session_state.bank_transactions
    ledger = st.session_state.ledger_transactions
    b = bank[bank.transaction_id.isin(match.get("bank_ids", []))] if not bank.empty else bank
    l = ledger[ledger.transaction_id.isin(match.get("ledger_ids", []))] if not ledger.empty else ledger
    return _format_txn_frame(b), _format_txn_frame(l)


def _render_review_queue() -> None:
    matches = st.session_state.matches
    open_matches = [(i, m) for i, m in enumerate(matches) if m.get("status") == "Pending review"]
    decisions = [(i, m) for i, m in enumerate(matches) if m.get("status") in {"Approved", "Rejected"}]
    open_exceptions = [(i, e) for i, e in enumerate(st.session_state.exceptions) if e.get("review_status") not in {"Resolved", "Not applicable"}]

    reviewer = st.text_input("Reviewer name", value=st.session_state.reviewer_name, key="reviewer_name_input", placeholder="Finance reviewer")
    st.session_state.reviewer_name = reviewer or "Finance Reviewer"

    pending_tab, exception_tab, manual_tab, history_tab = st.tabs([
        f"Suggested matches ({len(open_matches)})",
        f"Exceptions ({len(open_exceptions)})",
        "Manual match",
        "Review history",
    ])

    with pending_tab:
        st.caption("Every suggested match requires a finance reviewer decision. Reviewing does not post journals or change either original file.")
        if not open_matches:
            st.success("No suggested match groups are waiting for review.")
        for idx, match in open_matches:
            title = f"{match.get('match_type','Candidate')}  ·  {match.get('confidence_category','')}  ·  {match.get('confidence_score',0):.0f}/100"
            with st.expander(title, expanded=(len(open_matches) <= 3)):
                bank_lines, ledger_lines = _match_line_frame(match)
                left, right = st.columns(2, gap="large")
                with left:
                    st.markdown("**Bank statement**")
                    st.dataframe(bank_lines, use_container_width=True, hide_index=True)
                with right:
                    st.markdown("**ERP / general ledger**")
                    st.dataframe(ledger_lines, use_container_width=True, hide_index=True)
                st.markdown("**Matching evidence**")
                evidence = match.get("evidence", {})
                evidence_cols = st.columns(4)
                evidence_cols[0].metric("Match type", match.get("match_type", "—"))
                evidence_cols[1].metric("Confidence score", f"{match.get('confidence_score', 0):.0f}/100")
                evidence_cols[2].metric("Date tolerance", f"{evidence.get('date_difference_days', evidence.get('date_tolerance_days', '—'))} days")
                evidence_cols[3].metric("Currency", str((bank_lines.iloc[0].get("currency", "—") if not bank_lines.empty else "—")))
                if match.get("ai_explanation"):
                    st.info(match["ai_explanation"])
                cmt = st.text_area("Reviewer note (optional)", key=f"match_comment_{idx}", height=70, placeholder="Document why this match is accepted or rejected...")
                a, r, spacer = st.columns([1, 1, 4])
                with a:
                    if st.button("Approve match", key=f"approve_{idx}", type="primary", use_container_width=True):
                        ok, message = _approve_match(idx, cmt)
                        (st.success if ok else st.error)(message)
                        st.rerun()
                with r:
                    if st.button("Reject suggestion", key=f"reject_{idx}", use_container_width=True):
                        _reject_match(idx, cmt)
                        st.warning("Suggestion rejected and its transactions returned to exception review.")
                        st.rerun()

    with exception_tab:
        st.caption("Exceptions need classification, documentation or follow-up. Resolution here is a reviewer status only; it does not create accounting entries.")
        if not open_exceptions:
            st.success("No open exceptions.")
        for idx, exception in open_exceptions:
            heading = f"{exception.get('category','Exception')}  ·  {exception.get('source','')}  ·  {exception.get('currency','')} {_fmt_amount(exception.get('amount'))}"
            with st.expander(heading, expanded=(len(open_exceptions) <= 4)):
                st.markdown(f"**{exception.get('description','')}**")
                fields = st.columns(4)
                fields[0].metric("Date", str(exception.get("transaction_date") or "—"))
                fields[1].metric("Reference", str(exception.get("reference_number") or "—"))
                fields[2].metric("Difference", _fmt_amount(exception.get("difference"), exception.get("currency", "")))
                fields[3].metric("Review status", exception.get("review_status", "Pending"))
                st.write(exception.get("suggested_explanation", ""))
                st.caption(f"Suggested next step: {exception.get('suggested_resolution','')}")
                cmt = st.text_area("Finance reviewer note", value=exception.get("reviewer_comment", ""), key=f"exception_comment_{idx}", height=65)
                x1, x2, x3 = st.columns([1, 1, 1])
                with x1:
                    if st.button("Mark resolved", key=f"resolve_{idx}", type="primary", use_container_width=True):
                        _update_exception(idx, "Resolved", cmt)
                        st.rerun()
                with x2:
                    if st.button("Keep pending", key=f"pending_{idx}", use_container_width=True):
                        _update_exception(idx, "Pending", cmt)
                        st.rerun()
                with x3:
                    if st.button("Escalate", key=f"escalate_{idx}", use_container_width=True):
                        _update_exception(idx, "Escalated", cmt)
                        st.rerun()

    with manual_tab:
        st.caption("Create a manual candidate from transactions not already allocated to an active suggestion or approved match. Totals and currencies must agree exactly.")
        ids = _id_sets()
        active_bank = ids["bank_approved"] | ids["bank_pending"]
        active_ledger = ids["ledger_approved"] | ids["ledger_pending"]
        bank_available = st.session_state.bank_transactions[
            ~st.session_state.bank_transactions.transaction_id.isin(active_bank)
            & st.session_state.bank_transactions.signed_amount.notna()
        ]
        ledger_available = st.session_state.ledger_transactions[
            ~st.session_state.ledger_transactions.transaction_id.isin(active_ledger)
            & st.session_state.ledger_transactions.signed_amount.notna()
        ]
        if bank_available.empty or ledger_available.empty:
            st.info("All usable transactions are already in a suggested/approved group, or no unallocated transactions remain.")
        else:
            bank_ids = bank_available.transaction_id.tolist()
            ledger_ids = ledger_available.transaction_id.tolist()
            bank_labels = {r.transaction_id: f"{r.transaction_date} | {_fmt_amount(r.signed_amount, r.currency)} | {str(r.description)[:62]}" for r in bank_available.itertuples()}
            ledger_labels = {r.transaction_id: f"{r.transaction_date} | {_fmt_amount(r.signed_amount, r.currency)} | {str(r.description)[:62]}" for r in ledger_available.itertuples()}
            selected_bank = st.multiselect("Bank transaction(s)", options=bank_ids, format_func=lambda x: bank_labels.get(x, x), key="manual_bank_select")
            selected_ledger = st.multiselect("ERP transaction(s)", options=ledger_ids, format_func=lambda x: ledger_labels.get(x, x), key="manual_ledger_select")
            b_rows = bank_available[bank_available.transaction_id.isin(selected_bank)].to_dict("records")
            l_rows = ledger_available[ledger_available.transaction_id.isin(selected_ledger)].to_dict("records")
            if b_rows and l_rows:
                b_total = sum((r["signed_amount"] for r in b_rows), Decimal("0"))
                l_total = sum((r["signed_amount"] for r in l_rows), Decimal("0"))
                st.write(f"Bank selected total: **{_fmt_amount(b_total)}**  ·  ERP selected total: **{_fmt_amount(l_total)}**")
                valid, why = validate_match_group(b_rows, l_rows)
                if valid:
                    st.success(why)
                else:
                    st.warning(why)
                note = st.text_input("Reason for manual candidate (optional)", key="manual_match_note")
                if st.button("Create manual match for review", type="primary", disabled=not valid):
                    st.session_state.manual_match_counter += 1
                    match_id = f"MANUAL-{st.session_state.manual_match_counter:04d}"
                    st.session_state.matches.append({
                        "match_id": match_id,
                        "bank_ids": selected_bank.copy(),
                        "ledger_ids": selected_ledger.copy(),
                        "match_type": "Manual match",
                        "confidence_score": 100.0,
                        "confidence_category": "Manually assembled — pending approval",
                        "evidence": {"bank_total": str(b_total), "ledger_total": str(l_total), "currency_equal": True,
                                     "manual_reason": note, "validated_by_python": True},
                        "status": "Pending review", "reviewer_comment": note, "ai_explanation": "",
                    })
                    _log("Created manual match candidate", match_id, note)
                    _refresh_exceptions()
                    st.success("Manual candidate created. Approve it in Suggested matches after reviewing the evidence.")
                    st.rerun()

    with history_tab:
        if st.session_state.review_log:
            st.dataframe(pd.DataFrame(st.session_state.review_log), use_container_width=True, hide_index=True)
        else:
            st.info("Review decisions will appear here and in the Excel workpaper.")
        if decisions:
            st.caption(f"{len(decisions)} match groups have already received a reviewer decision.")


def _render_results() -> None:
    bank = st.session_state.bank_transactions
    ledger = st.session_state.ledger_transactions
    if bank.empty or ledger.empty:
        return
    summary = _summary()
    ids = _id_sets()
    st.markdown('<div class="section-kicker">Reconciliation workspace</div>', unsafe_allow_html=True)
    st.markdown(f"## {summary['reporting_period']}")
    st.caption(f"Bank: {summary['bank_file']}  ·  ERP: {summary['ledger_file']}")

    metric_cols = st.columns(5)
    metrics = [
        ("Bank rows", summary["bank_transaction_count"], "Extracted statement entries"),
        ("ERP rows", summary["ledger_transaction_count"], "Extracted ledger entries"),
        ("To review", summary["pending_review_groups"], "Suggested match groups"),
        ("Open exceptions", summary["open_exceptions"], "Need finance attention"),
        ("Approved groups", summary["approved_match_groups"], "Reviewer-confirmed"),
    ]
    for col, (label, value, note) in zip(metric_cols, metrics):
        with col:
            _render_metric(label, value, note)
    st.write("")

    completion = summary["approved_row_completion_percent"]
    progress_col, status_col = st.columns([2, 1])
    with progress_col:
        st.markdown(f"**Reviewer-approved transaction coverage** · {completion:.1f}%")
        st.progress(min(max(completion / 100, 0.0), 1.0))
        st.caption("Only finance-approved matches count as reconciled. AI suggestions never increase this measure.")
    with status_col:
        st.markdown('<div class="status-strip">', unsafe_allow_html=True)
        st.markdown(f"**{summary['reconciliation_status']}**")
        st.caption(f"{summary['matched_bank_rows']} bank rows and {summary['matched_ledger_rows']} ERP rows approved")
        st.markdown('</div>', unsafe_allow_html=True)

    overview_tab, review_tab, transaction_tab, export_tab = st.tabs([
        "Overview", "Finance review", "Transactions", "Excel workpaper",
    ])
    with overview_tab:
        left, right = st.columns([1.15, 1], gap="large")
        with left:
            st.markdown("### Work to complete")
            work_items = [
                ("Suggested match groups awaiting decision", summary["pending_review_groups"]),
                ("Bank rows in pending matches", summary["pending_bank_rows"]),
                ("ERP rows in pending matches", summary["pending_ledger_rows"]),
                ("Open exceptions", summary["open_exceptions"]),
                ("Unallocated bank rows", summary["unmatched_bank_rows"]),
                ("Unallocated ERP rows", summary["unmatched_ledger_rows"]),
            ]
            for label, count in work_items:
                st.markdown(
                    f'<div style="display:flex;justify-content:space-between;padding:10px 0;border-bottom:1px solid #E9EEF4;">'
                    f'<span style="color:#52647A;font-size:13px">{label}</span><b style="color:#172B4D">{count}</b></div>',
                    unsafe_allow_html=True,
                )
        with right:
            st.markdown("### Net transaction activity")
            activity = pd.DataFrame([
                {"Source": "Bank statement", "Net activity": float(Decimal(summary["bank_net_activity"]))},
                {"Source": "ERP ledger", "Net activity": float(Decimal(summary["ledger_net_activity"]))},
            ])
            st.bar_chart(activity.set_index("Source"), height=170)
            st.caption("Net cash activity is informational and is not a substitute for verified opening/closing balance reconciliation.")
        with st.expander("Document interpretation & extraction audit", expanded=False):
            for label, doc in [("Bank statement", st.session_state.bank_doc), ("ERP ledger", st.session_state.ledger_doc)]:
                if not doc:
                    continue
                st.markdown(f"**{label}: {doc.get('file_name')}**")
                a, b, c, d = st.columns(4)
                a.metric("Rows extracted", doc.get("row_count", 0))
                b.metric("AI interpretation", doc.get("mapping_confidence", 0))
                c.metric("Valid amounts", f"{doc.get('valid_amount_rate', 0)}%")
                d.metric("Valid dates", f"{doc.get('valid_date_rate', 0)}%")
                st.caption(f"Source: {doc.get('mapping_source')} · Table: {doc.get('selected_sheet') or 'PDF/CSV table'} · Method: {doc.get('extraction_method')}")
                if doc.get("mapping_summary"):
                    st.dataframe(pd.DataFrame(doc["mapping_summary"]), hide_index=True, use_container_width=True)
                for warning in doc.get("warnings", []):
                    st.warning(warning)

    with review_tab:
        _render_review_queue()

    with transaction_tab:
        st.caption("Source-level detail is retained, including original file name and row number. No transaction rows are silently removed.")
        bank_view, ledger_view = st.tabs([f"Bank statement ({len(bank)})", f"ERP ledger ({len(ledger)})"])
        with bank_view:
            st.dataframe(_format_txn_frame(bank), use_container_width=True, hide_index=True, height=430)
        with ledger_view:
            st.dataframe(_format_txn_frame(ledger), use_container_width=True, hide_index=True, height=430)

    with export_tab:
        st.markdown("### Finance workpaper")
        st.write("A detailed Excel workbook for the finance team: source transactions, proposed matches, review outcomes, exceptions, controls, extraction audit and reviewer history.")
        summary = _summary()
        excel_bytes = build_excel_report(
            summary=summary,
            bank_transactions=bank,
            ledger_transactions=ledger,
            matches=st.session_state.matches,
            exceptions=st.session_state.exceptions,
            review_log=st.session_state.review_log,
            bank_doc=st.session_state.bank_doc,
            ledger_doc=st.session_state.ledger_doc,
        )
        filename = "bank_reconciliation_finance_workpaper.xlsx"
        st.download_button(
            "Download detailed Excel workpaper",
            data=excel_bytes,
            file_name=filename,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            use_container_width=True,
        )
        st.caption("The report reflects the latest review decisions in this active session. Download it again after making further approvals, rejections or exception updates.")
        with st.expander("Workbook contents", expanded=False):
            sheets = [
                ("Executive Summary", "Control totals, activity, review coverage and reporting period."),
                ("Match Register", "Every proposed, manual, approved and rejected match group."),
                ("Match Line Details", "Every source transaction attached to every match candidate."),
                ("Bank Transactions", "All extracted bank statement rows and normalized values."),
                ("ERP Transactions", "All extracted ERP rows and normalized values."),
                ("Review Queue", "Items requiring finance action, with current status and comments."),
                ("Exceptions", "Unmatched records, duplicates, amount differences and other exceptions."),
                ("Unmatched Bank", "Bank rows not allocated to an active suggestion or approved match."),
                ("Unmatched ERP", "ERP rows not allocated to an active suggestion or approved match."),
                ("Pending Bank Approval", "Bank rows included in match candidates awaiting approval."),
                ("Pending ERP Approval", "ERP rows included in match candidates awaiting approval."),
                ("Extraction Audit", "AI field interpretation, selected worksheet, confidence and warnings."),
                ("Control Checks", "Row counts, invalid data counts, duplicates and approval integrity checks."),
                ("Review Log", "Timestamped finance review decisions."),
            ]
            st.dataframe(pd.DataFrame(sheets, columns=["Worksheet", "Contents"]), hide_index=True, use_container_width=True)


def _clear_run() -> None:
    st.session_state.bank_doc = None
    st.session_state.ledger_doc = None
    st.session_state.bank_transactions = pd.DataFrame()
    st.session_state.ledger_transactions = pd.DataFrame()
    st.session_state.matches = []
    st.session_state.exceptions = []
    st.session_state.review_log = []
    st.session_state.processing_complete = False
    st.session_state.upload_fingerprint = None
    st.session_state.run_timestamp = None


# ------------------------------- app header --------------------------------
st.markdown(
    '<div class="app-topbar"><div class="brand"><div class="brand-mark">⇄</div>'
    '<div><div class="brand-name">LedgerMatch</div><div class="brand-sub">Finance reconciliation workspace</div></div></div>'
    '<div class="top-status">● Session-based · AI-assisted · Finance-controlled</div></div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="hero"><div class="eyebrow">Automated reconciliation · Human-approved results</div>'
    '<div class="hero-title">Let the system reconcile. Let finance decide.</div>'
    '<div class="hero-copy">Upload a bank statement and an ERP ledger. LedgerMatch interprets the documents, compares transactions and prepares a detailed finance workpaper. Your team spends its time reviewing decisions, not aligning columns or comparing rows.</div></div>',
    unsafe_allow_html=True,
)

if not is_configured():
    st.error("AI setup is incomplete. Add GROQ_API_KEY and GROQ_MODEL in Streamlit Community Cloud → App settings → Secrets before processing documents. This version requires Groq interpretation and will not silently substitute basic header guessing.")
else:
    st.markdown('<div class="status-strip">● Groq document interpretation is configured. The model will identify the transaction tables, fields, date conventions and ledger debit/credit treatment automatically.</div>', unsafe_allow_html=True)

bank_col, ledger_col = st.columns(2, gap="large")
with bank_col:
    with st.container(border=True):
        st.markdown('<div class="upload-heading"><div class="upload-icon">▤</div>Bank statement</div><div class="upload-hint">Your bank-side source of record · PDF, Excel or CSV</div>', unsafe_allow_html=True)
        bank_file = st.file_uploader("Choose bank statement", type=["pdf", "xlsx", "xls", "csv"], key="bank_upload", label_visibility="collapsed")
with ledger_col:
    with st.container(border=True):
        st.markdown('<div class="upload-heading"><div class="upload-icon">▥</div>ERP / general ledger</div><div class="upload-hint">Your accounting-side transaction listing · PDF, Excel or CSV</div>', unsafe_allow_html=True)
        ledger_file = st.file_uploader("Choose ERP ledger", type=["pdf", "xlsx", "xls", "csv"], key="ledger_upload", label_visibility="collapsed")

current_fingerprint = _fingerprint(bank_file, ledger_file)
if st.session_state.processing_complete and current_fingerprint != st.session_state.upload_fingerprint:
    st.warning("The uploaded files have changed since the last reconciliation. Run the analysis again to replace the previous result.")

with st.container(border=True):
    run_col, status_col = st.columns([1.1, 2.3], vertical_alignment="center")
    with run_col:
        run_clicked = st.button("Analyze & reconcile  →", type="primary", use_container_width=True,
                                disabled=(bank_file is None or ledger_file is None or not is_configured()))
    with status_col:
        if bank_file and ledger_file:
            st.markdown(f"**Ready to analyze**  ·  {bank_file.name}  +  {ledger_file.name}")
        else:
            st.markdown("**Upload both files to begin**  ·  No column setup, worksheet selection or manual mapping required.")
    st.markdown('<div class="privacy-copy">Document interpretation sends file names, column headers and a small sample of transaction rows to Groq. Full document parsing and all monetary calculations run in the application. Only upload files your organization authorizes you to process with the configured AI provider.</div>', unsafe_allow_html=True)

if run_clicked:
    try:
        fingerprint = _fingerprint(bank_file, ledger_file)
        with st.status("Analyzing your documents", expanded=True) as status_box:
            st.write("Reading the bank statement and identifying its transaction table…")
            bank_doc = process_document_bytes(bank_file.name, bank_file.getvalue(), "bank", use_ai=True, require_ai=True)
            st.write("Reading the ERP ledger and interpreting its accounting conventions…")
            ledger_doc = process_document_bytes(ledger_file.name, ledger_file.getvalue(), "ledger", use_ai=True, require_ai=True)
            shared_warnings = apply_shared_currency(bank_doc, ledger_doc)
            bank_doc["warnings"].extend(shared_warnings)
            ledger_doc["warnings"].extend(shared_warnings)
            bank_transactions = bank_doc["transactions"]
            ledger_transactions = ledger_doc["transactions"]
            if bank_transactions.empty or ledger_transactions.empty:
                raise ValueError("One of the documents did not contain transaction rows. Check that the uploaded files are statement/ledger transaction listings, not summary-only reports.")
            if bank_transactions["signed_amount"].notna().sum() == 0:
                raise ValueError("No bank transaction amounts could be interpreted. The document may need a text-readable PDF or a detailed Excel/CSV export.")
            if ledger_transactions["signed_amount"].notna().sum() == 0:
                raise ValueError("No ERP transaction amounts could be interpreted. The document may need a detailed bank/cash ledger export.")
            st.write("Comparing signed amounts, dates, references, descriptions, currencies and grouped settlements…")
            matches = reconcile(bank_transactions, ledger_transactions, date_tolerance_days=3, max_group_size=4)
            st.session_state.bank_doc = bank_doc
            st.session_state.ledger_doc = ledger_doc
            st.session_state.bank_transactions = bank_transactions
            st.session_state.ledger_transactions = ledger_transactions
            st.session_state.matches = matches
            st.session_state.exceptions = []
            st.session_state.review_log = []
            st.session_state.processing_complete = True
            st.session_state.upload_fingerprint = fingerprint
            st.session_state.run_timestamp = datetime.now(timezone.utc).isoformat()
            _refresh_exceptions()
            status_box.update(label="Analysis complete", state="complete", expanded=False)
        st.success(f"Completed: {len(bank_transactions)} bank rows and {len(ledger_transactions)} ERP rows interpreted; {len(matches)} candidate match groups prepared. No candidate was auto-approved.")
    except Exception as exc:
        st.error(f"Reconciliation could not be completed: {exc}")

if st.session_state.processing_complete:
    if current_fingerprint == st.session_state.upload_fingerprint:
        _render_results()
    else:
        st.info("Upload files are different from the last completed run. Select Analyze & reconcile to create a fresh workpaper.")

st.markdown(
    '<div class="footer-note">LedgerMatch is decision support, not an accounting authorization system. Original transactions are preserved; Python validates amounts and matching totals; Groq interprets document layout only. Suggested matches require finance approval. Review history and results are held in the active Streamlit session in this MVP, so export the Excel workpaper before the session ends.</div>',
    unsafe_allow_html=True,
)
