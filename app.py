"""Fincept — polished FinTech-style Streamlit reconciliation workspace.

The UI is intentionally separated into Dashboard, Upload Files, Reconciliation,
and Reports. Existing Groq document interpretation, four-pass matching,
finance-review controls and Excel workpaper generation are preserved.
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
from reconciliation import reconcile_detailed, validate_match_group
from report_export import build_excel_report

import utils.transport
import utils.session
st.set_page_config(
    page_title="Fincept | Finance Reconciliation",
    page_icon="⇄",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ------------------------------- design system ------------------------------
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
    :root {
      --navy:#102B43; --navy-2:#173F5F; --teal:#159E9A; --teal-dark:#0F807C; --emerald:#16A085;
      --teal-soft:#E6F6F5; --ink:#172B3A; --muted:#5A6F82; --line:#E2EAF0;
      --canvas:#F5F8FA; --white:#FFFFFF; --green:#16A085; --green-bg:#E7F5EF;
      --amber:#A76512; --amber-bg:#FFF3E3; --red:#B93838; --red-bg:#FCECEC;
      --grey-bg:#EEF2F6;
    }
    html, body, [class*="css"] { font-family:'Inter',sans-serif; }
    .stApp { background:var(--canvas); color:var(--ink); }
    [data-testid="stHeader"] { background:transparent; }
    [data-testid="stToolbar"] { right:1.2rem; }
    .block-container { max-width:1500px; padding-top:1.55rem; padding-bottom:3rem; }
    h1,h2,h3 { font-family:'Inter',sans-serif !important; color:var(--navy) !important; letter-spacing:-.025em; }
    h1 { font-size:1.9rem !important; font-weight:800 !important; }
    h2 { font-size:1.32rem !important; font-weight:800 !important; }
    h3 { font-size:1.03rem !important; font-weight:750 !important; }
    p, label, li { color:var(--ink); }

    /* Sidebar */
    [data-testid="stSidebar"] { background:var(--navy); border-right:1px solid #1B405C; }
    [data-testid="stSidebar"] > div:first-child { padding-top:1.1rem; }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
    [data-testid="stSidebar"] label { color:#DCE8F1 !important; }
    .sidebar-brand { display:flex; align-items:center; gap:11px; padding:7px 7px 22px; margin-bottom:17px;
      border-bottom:1px solid rgba(226,238,247,.15); }
    .sidebar-mark { width:42px; height:42px; border-radius:13px; display:flex; align-items:center;
      justify-content:center; background:linear-gradient(145deg,#0F8B8D,#36B6AD); color:white;
      font-size:22px; font-weight:800; box-shadow:0 8px 20px rgba(0,0,0,.18); }
    .sidebar-name { color:#FFFFFF; font:800 17px 'Manrope',sans-serif; line-height:1.1; }
    .sidebar-sub { color:#AFC4D4; font-size:9px; margin-top:4px; letter-spacing:.12em; text-transform:uppercase; }
    [data-testid="stSidebar"] [data-testid="stRadio"] > label { color:#AFC4D4 !important; font-size:10px;
      font-weight:800; text-transform:uppercase; letter-spacing:.13em; margin:0 0 8px 8px; }
    [data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] { gap:5px; }
    [data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] label {
      border-radius:10px; padding:9px 11px; color:#DCE8F1 !important; transition:all .15s ease; }
    [data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] label:hover { background:rgba(255,255,255,.08); }
    [data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked) {
      background:rgba(15,139,141,.23); border:1px solid rgba(69,205,194,.26); }
    [data-testid="stSidebar"] [data-testid="stRadio"] input[type="radio"] { display:none !important; }
    [data-testid="stSidebar"] [data-testid="stRadio"] [data-baseweb="radio"] > div:first-child { display:none !important; }
    [data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] label p { color:#FFFFFF !important; font-weight:650; }
    .sidebar-status { margin-top:24px; padding:13px; border:1px solid rgba(226,238,247,.16);
      background:rgba(255,255,255,.05); border-radius:12px; }
    .sidebar-status-title { color:#FFFFFF; font-size:11px; font-weight:800; }
    .sidebar-status-copy { color:#B4C7D6; font-size:10px; line-height:1.45; margin-top:5px; display:flex; align-items:center; gap:6px; }
    .sidebar-status-dot { width:7px; height:7px; border-radius:50%; display:inline-block; flex-shrink:0; }
    [data-testid="stSidebar"] .stButton > button { background:rgba(255,255,255,.07); color:#FFFFFF;
      border:1px solid rgba(226,238,247,.25); border-radius:10px; font-weight:650; margin-top:10px; }
    [data-testid="stSidebar"] .stButton > button:hover:not(:disabled) { background:rgba(15,139,141,.28);
      border-color:rgba(69,205,194,.45); color:#FFFFFF; }
    [data-testid="stSidebar"] .stButton > button:disabled { background:rgba(255,255,255,.03);
      color:#9FB4C7; border-color:rgba(226,238,247,.12); opacity:1; }

    /* Main header and page headings */
    .topbar { display:flex; align-items:center; justify-content:space-between; gap:12px;
      padding:0 0 17px; margin-bottom:24px; border-bottom:1px solid var(--line); }
    .topbar-kicker { color:var(--muted); text-transform:uppercase; font-size:10px; font-weight:800; letter-spacing:.12em; }
    .topbar-title { color:var(--navy); font:800 15px 'Manrope',sans-serif; margin-top:3px; }
    .topbar-chip { border:1px solid #D6E4E9; background:white; color:#42616F; border-radius:99px;
      padding:7px 11px; font-size:11px; font-weight:700; white-space:nowrap; }
    .page-eyebrow { color:var(--teal); font-size:10px; text-transform:uppercase; letter-spacing:.13em; font-weight:800; margin-bottom:6px; }
    .page-title { color:var(--navy); font:800 27px 'Manrope',sans-serif; letter-spacing:-.04em; margin:0 0 6px; }
    .page-subtitle { color:var(--muted); font-size:13px; line-height:1.55; margin-bottom:22px; max-width:850px; }

    /* Cards and status */
    [data-testid="stVerticalBlockBorderWrapper"] { background:var(--white); border:1px solid var(--line);
      border-radius:15px; box-shadow:0 4px 16px rgba(16,42,67,.035); }
    .metric-card { background:#FFFFFF; border:1px solid var(--line); border-top:3px solid var(--teal); border-radius:15px; padding:15px 16px;
      min-height:122px; box-shadow:0 4px 15px rgba(16,42,67,.035); transition:transform .15s ease, box-shadow .15s ease; }
    .metric-card:hover { transform:translateY(-2px); box-shadow:0 8px 22px rgba(16,42,67,.07); }
    .metric-top { display:flex; justify-content:space-between; align-items:center; gap:8px; }
    .metric-label { font-size:10px; color:var(--muted); font-weight:800; text-transform:uppercase; letter-spacing:.07em; }
    .metric-icon { width:31px; height:31px; display:flex; justify-content:center; align-items:center; border-radius:10px;
      background:var(--teal-soft); color:var(--teal-dark); font-size:15px; }
    .metric-value { font:800 26px 'Manrope',sans-serif; color:var(--navy); margin-top:11px; }
    .metric-note { color:var(--muted); font-size:10px; margin-top:2px; }
    .panel { background:#FFFFFF; border:1px solid var(--line); border-radius:15px; padding:17px 18px;
      box-shadow:0 4px 16px rgba(16,42,67,.025); }
    .panel-title { font:750 14px 'Manrope',sans-serif; color:var(--navy); margin-bottom:5px; }
    .panel-copy { color:#3B5266; font-size:12px; line-height:1.5; }
    .status-strip { border:1px solid #CDE7E3; background:#EFF8F6; border-radius:12px; padding:11px 14px;
      color:#155E5B; font-size:12px; }
    .status-legend { display:flex; gap:13px; flex-wrap:wrap; margin:4px 0 13px; }
    .legend-item { color:#52687A; font-size:11px; display:flex; align-items:center; gap:6px; }
    .legend-dot { width:8px; height:8px; border-radius:50%; display:inline-block; }
    .upload-heading { display:flex; align-items:center; gap:10px; font:750 14px 'Manrope',sans-serif; color:var(--navy); margin-bottom:5px; }
    .upload-icon { width:36px; height:36px; border-radius:11px; background:var(--teal-soft); color:var(--teal-dark);
      display:flex; align-items:center; justify-content:center; font-size:18px; }
    .upload-hint { color:#3B5266; font-size:12px; margin-bottom:12px; line-height:1.5; }
    [data-testid="stFileUploader"] { border:1.5px dashed #7CC4C2; border-radius:12px; background:#F2FAF9; padding:10px; }
    [data-testid="stFileUploader"] section { padding:10px; }
    [data-testid="stFileUploader"] small { color:#4A6275 !important; font-size:11px !important; }
    [data-testid="stFileUploader"] button { background:var(--teal) !important; color:#FFFFFF !important;
      border:none !important; border-radius:9px !important; font-weight:700 !important; padding:6px 14px !important; }
    [data-testid="stFileUploader"] button * { color:#FFFFFF !important; }
    [data-testid="stFileUploader"] button:hover { background:var(--teal-dark) !important; color:#FFFFFF !important; }
    .small-note { color:#3B5266; font-size:11px; line-height:1.5; }
    .footer-note { border-top:1px solid var(--line); margin-top:34px; padding-top:13px; color:var(--muted); font-size:10px; }

    /* Inputs, buttons, tables */
    .stButton > button, .stDownloadButton > button { border-radius:10px; min-height:42px; font-weight:750;
      border:1px solid #D7E2E9; transition:all .15s ease; }
    .stButton > button[kind="primary"] { background:var(--teal) !important; border-color:var(--teal) !important; color:#FFFFFF !important; }
    .stButton > button[kind="primary"]:hover { background:var(--teal-dark) !important; border-color:var(--teal-dark) !important; color:#FFFFFF !important; }
    .stButton > button[kind="primary"]:not(:disabled) p, .stDownloadButton > button p { color:#FFFFFF !important; }
    .stButton > button:disabled {
      background:#E2EAF0 !important; border-color:#CBD5E1 !important; color:#64748B !important;
      opacity:1 !important; cursor:not-allowed !important; }
    .stButton > button:disabled p { color:#64748B !important; }
    .stButton > button[kind="primary"]:disabled {
      background:var(--teal) !important; border-color:var(--teal) !important; color:#FFFFFF !important;
      opacity:0.65 !important; cursor:not-allowed !important; }
    .stButton > button[kind="primary"]:disabled p { color:#FFFFFF !important; }
    [data-testid="stSidebar"] .stButton > button,
    [data-testid="stSidebar"] .stButton > button:disabled {
      background:rgba(255,255,255,.08) !important; border:1px solid rgba(226,238,247,.25) !important;
      color:#DCE8F1 !important; opacity:1 !important; }
    [data-testid="stSidebar"] .stButton > button:disabled {
      color:#9FB5C7 !important; border-color:rgba(226,238,247,.16) !important; }
    [data-testid="stSidebar"] .stButton > button:hover:not(:disabled) {
      background:rgba(15,139,141,.28) !important; border-color:#36B6AD !important; color:#FFFFFF !important; }
    [data-testid="stSidebar"] .stButton > button p,
    [data-testid="stSidebar"] .stButton > button:disabled p { color:inherit !important; }
    .stDownloadButton > button { background:var(--teal); border-color:var(--teal); color:white; }
    .stDownloadButton > button:hover { background:var(--teal-dark); border-color:var(--teal-dark); color:white; }
    .stButton > button:focus, .stDownloadButton > button:focus { box-shadow:0 0 0 3px rgba(15,139,141,.18); }
    [data-testid="stTabs"] [role="tab"] { border-radius:9px 9px 0 0; font-weight:700; color:var(--muted); }
    [data-testid="stTabs"] [aria-selected="true"] { color:var(--teal-dark) !important; }
    [data-testid="stExpander"] { border:1px solid var(--line); border-radius:11px; background:white; }
    [data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:10px; overflow:hidden; }
    div[data-testid="stAlert"] { border-radius:10px; }
    div[data-testid="stProgress"] > div > div > div { background:var(--teal); }
    .review-label { font-size:10px; color:var(--muted); text-transform:uppercase; font-weight:800; letter-spacing:.08em; }
    .step-card { background:var(--white); border:1px solid var(--line); border-top:3px solid var(--teal); border-radius:12px; padding:15px 16px; height:100%; margin-bottom:6px; transition:transform .15s ease, box-shadow .15s ease; }
    .step-card:hover { transform:translateY(-2px); box-shadow:0 8px 20px rgba(16,42,67,.06); }
    .step-badge { width:26px; height:26px; border-radius:8px; background:var(--teal-soft); color:var(--teal);
      font:800 12px 'Manrope',sans-serif; display:inline-flex; align-items:center; justify-content:center; margin-bottom:10px; }
    .step-title { font:750 13px 'Manrope',sans-serif; color:var(--navy); margin-bottom:4px; }
    .sidebar-profile { margin-top:20px; padding:12px; border-top:1px solid rgba(226,238,247,.15);
      display:flex; align-items:center; gap:10px; }
    .sidebar-avatar { width:34px; height:34px; border-radius:10px; background:rgba(21,158,154,.25);
      border:1px solid rgba(21,158,154,.5); color:#FFFFFF; font:700 12px 'Inter',sans-serif;
      display:flex; align-items:center; justify-content:center; flex-shrink:0; }
    .sidebar-profile-name { color:#FFFFFF; font-size:12px; font-weight:700; line-height:1.2; }
    .sidebar-profile-role { color:#9FB5C7; font-size:10px; margin-top:2px; }
    .file-meta-pill { display:inline-flex; align-items:center; gap:8px; padding:6px 11px; border-radius:8px;
      background:var(--green-bg); color:var(--green); font-size:12px; font-weight:600; margin-top:6px; }
    .empty-hero { text-align:center; padding:14px 12px 6px; }
    .empty-hero-icon { width:48px; height:48px; border-radius:14px; background:var(--teal-soft); color:var(--teal);
      display:inline-flex; align-items:center; justify-content:center; margin-bottom:10px; }

    @media (max-width:900px) {
      .block-container { padding:1.1rem 1rem 2rem; }
      .page-title { font-size:23px; }
      .metric-card { min-height:110px; padding:13px; }
      .metric-value { font-size:23px; }
    }
    @media (max-width:640px) {
      html, body, .stApp { overflow-x:hidden; }
      [data-testid="stSidebar"] { min-width:0; }
      .block-container { padding:.85rem .75rem 1.5rem; max-width:100%; }
      .topbar { flex-wrap:wrap; gap:8px; padding-bottom:12px; margin-bottom:16px; }
      .topbar-chip { display:none; }
      .page-title { font-size:21px; }
      .metric-card { min-height:auto; margin-bottom:8px; }
      .metric-value { font-size:21px; }
      .step-card, .panel { margin-bottom:8px; }
      [data-testid="stHorizontalBlock"] { flex-wrap:wrap; gap:.75rem; }
      [data-testid="stDataFrame"] { font-size:11px; max-width:100%; overflow-x:auto; }
    }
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
        "matching_ambiguities": [],
        "pass_summary": [],
        "exceptions": [],
        "review_log": [],
        "processing_complete": False,
        "upload_fingerprint": None,
        "run_timestamp": None,
        "reviewer_name": "Finance Reviewer",
        "active_report": None,
        "manual_match_counter": 0,
        "bank_upload_bytes": None,
        "ledger_upload_bytes": None,
        "bank_upload_name": None,
        "ledger_upload_name": None,
        "active_page": "Dashboard",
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
        "auto_approved_pass1_groups": sum(1 for m in approved_groups if m.get("auto_approved")),
        "finance_approved_groups": sum(1 for m in approved_groups if not m.get("auto_approved")),
        "rejected_match_groups": len(rejected_groups),
        "matching_ambiguities": len(st.session_state.matching_ambiguities),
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
        matching_ambiguities=st.session_state.matching_ambiguities,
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
        st.caption("Pass 1 exact, unique matches are automatically approved. Passes 2–4 remain pending until a finance reviewer approves or rejects them. Reviewing does not post journals or change either original file.")
        auto_pass1 = [m for m in matches if m.get("auto_approved") and m.get("match_pass") == 1]
        if auto_pass1:
            with st.expander(f"Pass 1 — automatically approved exact matches ({len(auto_pass1)})", expanded=False):
                st.dataframe(pd.DataFrame([{
                    "Match ID": m.get("match_id"),
                    "Pass": m.get("pass_label"),
                    "Bank IDs": ", ".join(m.get("bank_ids", [])),
                    "ERP IDs": ", ".join(m.get("ledger_ids", [])),
                    "Status": m.get("status"),
                } for m in auto_pass1]), use_container_width=True, hide_index=True)
        if not open_matches:
            st.success("No Pass 2–4 suggestions are waiting for review.")
        for idx, match in open_matches:
            title = f"{match.get('pass_label', 'Manual candidate')}  ·  {match.get('match_type','Candidate')}  ·  {match.get('review_guidance','Finance review')}"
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
                evidence_cols[0].metric("Matching pass", f"Pass {match.get('match_pass', 'Manual')}")
                evidence_cols[1].metric("Match type", match.get("match_type", "—"))
                evidence_cols[2].metric("Date difference", f"{evidence.get('date_difference_days', evidence.get('date_tolerance_days', '—'))} days")
                evidence_cols[3].metric("Currency", str((bank_lines.iloc[0].get("currency", "—") if not bank_lines.empty else "—")))
                if match.get("pass_label"):
                    st.info(match["pass_label"])
                st.json(evidence, expanded=False)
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
                        "match_pass": None,
                        "pass_number": None,
                        "pass_label": "Manual finance-created match",
                        "match_rule": "Manual finance-created match",
                        "approval_method": "Finance review required",
                        "auto_approved": False,
                        "review_guidance": "Manual finance review required",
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
            st.caption(f"{len(decisions)} match groups are already approved (automatically or by finance) or rejected.")


# ------------------------------- page helpers -------------------------------
def _payload_fingerprint() -> str | None:
    bank_bytes = st.session_state.get("bank_upload_bytes")
    ledger_bytes = st.session_state.get("ledger_upload_bytes")
    bank_name = st.session_state.get("bank_upload_name")
    ledger_name = st.session_state.get("ledger_upload_name")
    if not bank_bytes or not ledger_bytes or not bank_name or not ledger_name:
        return None
    digest = hashlib.sha256()
    digest.update(bank_name.encode("utf-8"))
    digest.update(bank_bytes)
    digest.update(ledger_name.encode("utf-8"))
    digest.update(ledger_bytes)
    return digest.hexdigest()


def _duplicate_transaction_ids() -> set[str]:
    found: set[str] = set()
    for item in st.session_state.exceptions:
        if "duplicate" not in str(item.get("category", "")).lower():
            continue
        txn_id = str(item.get("transaction_id", ""))
        if txn_id and " | " not in txn_id and "Bank:" not in txn_id:
            found.add(txn_id)
    return found


def _kpi_card(label: str, value: Any, note: str, icon: str) -> None:
    st.markdown(
        f'<div class="metric-card"><div class="metric-top"><div class="metric-label">{label}</div>'
        f'<div class="metric-icon">{icon}</div></div><div class="metric-value">{value}</div>'
        f'<div class="metric-note">{note}</div></div>',
        unsafe_allow_html=True,
    )


def _page_heading(eyebrow: str, title: str, subtitle: str) -> None:
    st.markdown(
        f'<div class="page-eyebrow">{eyebrow}</div><div class="page-title">{title}</div>'
        f'<div class="page-subtitle">{subtitle}</div>',
        unsafe_allow_html=True,
    )


def _go_to_page(page: str) -> None:
    st.session_state.active_page = page


def _render_dashboard() -> None:
    _page_heading(
        "Finance operations / Overview",
        "Reconciliation dashboard",
        "A clear view of transaction coverage, review workload and exceptions across your latest reconciliation.",
    )
    if not st.session_state.processing_complete:
        if not is_configured():
            st.error("Groq is not configured. Add `GROQ_API_KEY` and `GROQ_MODEL` to Streamlit Secrets.")
        placeholder_cols = st.columns(4, gap="medium")
        placeholder_cards = [
            ("Total Transactions", "—", "Awaiting upload", "▤"),
            ("Matched Transactions", "—", "4-pass engine", "✓"),
            ("Unmatched Transactions", "—", "Exceptions to review", "↗"),
            ("Reconciliation Accuracy", "—", "Coverage %", "%"),
        ]
        for col, item in zip(placeholder_cols, placeholder_cards):
            with col:
                _kpi_card(*item)
        st.write("")
        with st.container(border=True):
            h_left, h_right = st.columns([3, 1], vertical_alignment="center")
            with h_left:
                st.markdown("#### How it works")
            with h_right:
                st.button(
                    "Upload Files",
                    type="primary",
                    use_container_width=True,
                    key="dash_empty_upload_btn",
                    on_click=_go_to_page,
                    args=("Upload Files",),
                )
            step_cols = st.columns(3, gap="medium")
            steps = [
                ("1", "Upload Files", "Upload your bank statement and ERP/ledger file (PDF, Excel, or CSV)."),
                ("2", "Reconciliation", "Fincept extracts tables and runs the 4 sequential matching passes."),
                ("3", "Review & Reports", "Approve or reject matches and export your Excel workpaper."),
            ]
            for col, (num, title, copy) in zip(step_cols, steps):
                with col:
                    st.markdown(
                        f'<div class="step-card"><div class="step-badge">{num}</div>'
                        f'<div class="step-title">{title}</div>'
                        f'<div class="step-copy">{copy}</div></div>',
                        unsafe_allow_html=True,
                    )
            st.markdown('<div style="padding-bottom:18px;"></div>', unsafe_allow_html=True)
        return

    summary = _summary()
    total_rows = summary["bank_transaction_count"] + summary["ledger_transaction_count"]
    matched_rows = summary["matched_bank_rows"] + summary["matched_ledger_rows"]
    unmatched_rows = max(total_rows - matched_rows, 0)
    accuracy = summary["approved_row_completion_percent"]

    cols = st.columns(4, gap="medium")
    cards = [
        ("Total Transactions", total_rows, f"{summary['bank_transaction_count']} bank · {summary['ledger_transaction_count']} ERP", "▤"),
        ("Matched Transactions", matched_rows, "Approved and allocated rows", "✓"),
        ("Unmatched Transactions", unmatched_rows, "Includes items awaiting review", "↗"),
        ("Reconciliation Accuracy", f"{accuracy:.1f}%", summary["reconciliation_status"], "%"),
    ]
    for col, item in zip(cols, cards):
        with col:
            _kpi_card(*item)

    st.write("")
    q1, q2, _ = st.columns([1.1, 1.2, 2.7])
    with q1:
        st.button(
            "Upload New Files",
            use_container_width=True,
            key="dash_pop_upload_btn",
            on_click=_go_to_page,
            args=("Upload Files",),
        )
    with q2:
        st.button(
            "Go to Reconciliation",
            type="primary",
            use_container_width=True,
            key="dash_pop_recon_btn",
            on_click=_go_to_page,
            args=("Reconciliation",),
        )

    st.write("")
    chart_col, activity_col = st.columns([1.35, 1], gap="large")
    with chart_col:
        with st.container(border=True):
            st.markdown("#### Matched vs unmatched transactions")
            chart_df = pd.DataFrame(
                {"Transactions": [matched_rows, unmatched_rows]},
                index=["Matched", "Unmatched"],
            )
            st.bar_chart(chart_df, color="#159E9A", height=220)
    with activity_col:
        with st.container(border=True):
            st.markdown("#### Recent reconciliation activity")
            history = st.session_state.get("reviewer_history", [])
            if history:
                for entry in reversed(history[-4:]):
                    st.caption(f"**{entry.get('action', 'Action')}** · {entry.get('item_id', '')} — {entry.get('timestamp', '')}")
            else:
                st.caption("No reviewer actions recorded yet in this session.")

    st.write("")
    left, right = st.columns([1.45, 1], gap="large")
    with left:
        with st.container(border=True):
            st.markdown("#### Reconciliation progress")
            progress = summary["approved_row_completion_percent"]
            st.markdown(f"<div style='font:800 27px Manrope;color:#102A43'>{progress:.1f}%</div>", unsafe_allow_html=True)
            st.progress(min(max(progress / 100, 0), 1))
            st.caption("Percentage of all source rows covered by approved matches. Pending suggestions do not count as approved.")
            status = summary["reconciliation_status"]
            if status == "Reconciled":
                st.success(status)
            elif status in {"Partially reconciled", "Matches approved — exceptions open"}:
                st.warning(status)
            else:
                st.info(status)
            st.caption(f"Reporting period: {summary['reporting_period']}  ·  Last run: {st.session_state.run_timestamp or '—'}")
    with right:
        with st.container(border=True):
            st.markdown("#### Finance team workload")
            workload = [
                ("Match groups awaiting approval", summary["pending_review_groups"]),
                ("Open exceptions", summary["open_exceptions"]),
                ("Ambiguous candidate groups", summary["matching_ambiguities"]),
                ("Approved match groups", summary["approved_match_groups"]),
            ]
            for label, value in workload:
                st.markdown(
                    f"<div style='display:flex;justify-content:space-between;gap:12px;padding:9px 0;border-bottom:1px solid #EAF0F4'>"
                    f"<span style='font-size:12px;color:#5F7485'>{label}</span><b style='font-size:13px;color:#102A43'>{value}</b></div>",
                    unsafe_allow_html=True,
                )
            st.caption("Pass 1 unique exact matches are auto-approved. Passes 2–4 remain subject to finance review.")

    st.write("")
    pass_col, activity_col = st.columns([1.2, 1], gap="large")
    with pass_col:
        with st.container(border=True):
            st.markdown("#### Sequential matching performance")
            if st.session_state.pass_summary:
                pass_frame = pd.DataFrame(st.session_state.pass_summary).rename(columns={
                    "pass_number": "Pass", "pass_label": "Matching rule", "match_groups": "Groups",
                    "auto_approved": "Auto-approved", "pending_finance_review": "Pending review",
                    "ambiguous_items": "Ambiguous",
                })
                st.dataframe(pass_frame, use_container_width=True, hide_index=True)
            else:
                st.info("Matching pass details will appear after reconciliation.")
    with activity_col:
        with st.container(border=True):
            st.markdown("#### Net activity comparison")
            activity = pd.DataFrame([
                {"Source": "Bank statement", "Net activity": float(Decimal(summary["bank_net_activity"]))},
                {"Source": "ERP ledger", "Net activity": float(Decimal(summary["ledger_net_activity"]))},
            ])
            st.bar_chart(activity.set_index("Source"), height=190)
            st.caption("Net activity is informational. It is not a substitute for an opening/closing-balance reconciliation.")

    with st.expander("Source files and extraction quality", expanded=False):
        for title, doc in [("Bank statement", st.session_state.bank_doc), ("ERP / general ledger", st.session_state.ledger_doc)]:
            if not doc:
                continue
            st.markdown(f"**{title} · {doc.get('file_name', '')}**")
            a, b, c, d = st.columns(4)
            a.metric("Rows extracted", doc.get("row_count", 0))
            b.metric("AI interpretation", doc.get("mapping_confidence", 0))
            c.metric("Valid amounts", f"{doc.get('valid_amount_rate', 0)}%")
            d.metric("Valid dates", f"{doc.get('valid_date_rate', 0)}%")
            st.caption(f"Source: {doc.get('mapping_source')} · Worksheet/table: {doc.get('selected_sheet') or 'PDF/CSV table'} · Extraction: {doc.get('extraction_method')}")
            for warning in doc.get("warnings", []):
                st.warning(warning)


def _transaction_status(txn_id: str, duplicate_ids: set[str], ids: dict[str, set[str]], source: str) -> str:
    approved_key = "bank_approved" if source == "bank" else "ledger_approved"
    pending_key = "bank_pending" if source == "bank" else "ledger_pending"
    if txn_id in duplicate_ids:
        return "Duplicate"
    if txn_id in ids[approved_key]:
        return "Matched"
    if txn_id in ids[pending_key]:
        return "Pending review"
    return "Unmatched"


def _status_styled_frame(frame: pd.DataFrame, source: str) -> pd.io.formats.style.Styler | pd.DataFrame:
    shown = _format_txn_frame(frame)
    if shown.empty:
        return shown
    ids = _id_sets()
    duplicate_ids = _duplicate_transaction_ids()
    shown["Status"] = shown["transaction_id"].astype(str).map(
        lambda txn_id: _transaction_status(txn_id, duplicate_ids, ids, source)
    )
    colors = {
        "Matched": "background-color: #E7F5EF; color: #13734F; font-weight: 700;",
        "Pending review": "background-color: #FFF3E3; color: #96570B; font-weight: 700;",
        "Unmatched": "background-color: #FCECEC; color: #A33131; font-weight: 700;",
        "Duplicate": "background-color: #F0EAFB; color: #6741A5; font-weight: 700;",
    }
    return shown.style.map(lambda value: colors.get(value, ""), subset=["Status"])


def _render_reconciliation() -> None:
    _page_heading(
        "Finance operations / Review centre",
        "Reconciliation",
        "Review suggested matches, resolve exceptions and inspect the source transactions behind every decision.",
    )
    if not st.session_state.processing_complete:
        with st.container(border=True):
            st.markdown(
                '<div class="empty-hero">'
                '<div class="empty-hero-icon">'
                '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">'
                '<path d="M16 3h5v5M4 20L21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/></svg></div>'
                '<h4>No reconciliation ready yet</h4>'
                '<p style="color:#5A6F82;font-size:13px;margin-bottom:14px;">'
                'Upload your bank statement and ERP/ledger file to run the 4-pass matching engine.</p>'
                '</div>',
                unsafe_allow_html=True,
            )
            _, cta_col, _ = st.columns([1.4, 1, 1.4])
            with cta_col:
                st.button(
                    "Upload Files",
                    type="primary",
                    use_container_width=True,
                    key="recon_empty_upload_btn",
                    on_click=_go_to_page,
                    args=("Upload Files",),
                )
            st.write("")
            preview_cols = st.columns(3, gap="medium")
            previews = [
                ("1. Upload bank & ERP files", "Import PDF, Excel, or CSV exports with automatic layout detection."),
                ("2. Analyze & match", "Run Pass 1–4 sequential matching across amounts, dates, and references."),
                ("3. Review & approve", "Inspect side-by-side lines, resolve exceptions, and export workpapers."),
            ]
            for col, (title, copy) in zip(preview_cols, previews):
                with col:
                    st.markdown(
                        f'<div class="panel"><div class="panel-title">{title}</div>'
                        f'<div class="panel-copy">{copy}</div></div>',
                        unsafe_allow_html=True,
                    )
            st.markdown('<div style="padding-bottom:14px;"></div>', unsafe_allow_html=True)
        return

    summary = _summary()
    a, b, c, d = st.columns(4)
    a.metric("Pass 1 auto-approved", summary["auto_approved_pass1_groups"])
    b.metric("Awaiting review", summary["pending_review_groups"])
    c.metric("Open exceptions", summary["open_exceptions"])
    d.metric("Ambiguities held", summary["matching_ambiguities"])

    review_tab, transactions_tab, passes_tab = st.tabs(["Finance review", "Transactions", "Matching passes"])
    with review_tab:
        _render_review_queue()
    with transactions_tab:
        st.markdown("#### Transaction status legend")
        st.markdown(
            '<div class="status-legend">'
            '<span class="legend-item"><i class="legend-dot" style="background:#21966E"></i>Matched</span>'
            '<span class="legend-item"><i class="legend-dot" style="background:#D69A37"></i>Pending review</span>'
            '<span class="legend-item"><i class="legend-dot" style="background:#C84B4B"></i>Unmatched</span>'
            '<span class="legend-item"><i class="legend-dot" style="background:#8057B7"></i>Duplicate</span>'
            '</div>',
            unsafe_allow_html=True,
        )
        bank_view, ledger_view = st.tabs([
            f"Bank statement · {len(st.session_state.bank_transactions)}",
            f"ERP ledger · {len(st.session_state.ledger_transactions)}",
        ])
        with bank_view:
            st.dataframe(_status_styled_frame(st.session_state.bank_transactions, "bank"), use_container_width=True, hide_index=True, height=460)
        with ledger_view:
            st.dataframe(_status_styled_frame(st.session_state.ledger_transactions, "ledger"), use_container_width=True, hide_index=True, height=460)
    with passes_tab:
        st.markdown("#### Four-pass matching sequence")
        if st.session_state.pass_summary:
            st.dataframe(pd.DataFrame(st.session_state.pass_summary), use_container_width=True, hide_index=True)
        pass_explain = [
            ("Pass 1", "Same signed amount, same non-empty reference, same date and same currency.", "Unique matches can be auto-approved."),
            ("Pass 2", "Same signed amount and date, but reference differs or is missing.", "Finance review required."),
            ("Pass 3", "Same signed amount and currency, within the configured date tolerance.", "Finance review required."),
            ("Pass 4", "One-to-many or many-to-one combinations with an exact total.", "Finance review required."),
        ]
        for name, rule, action in pass_explain:
            with st.container(border=True):
                st.markdown(f"**{name} · {rule}**")
                st.caption(action)
        st.info("Each pass only examines transactions remaining after earlier passes. Ambiguous candidates are held for investigation instead of being forced into a weaker pass.")


def _render_reports() -> None:
    _page_heading(
        "Finance operations / Output centre",
        "Reports & workpapers",
        "Generate a detailed Excel workpaper that gives finance reviewers complete evidence, controls, and decisions in one place.",
    )
    if not st.session_state.processing_complete:
        with st.container(border=True):
            st.markdown("#### No workpaper ready yet")
            st.write("Finish a reconciliation to export your detailed Excel workpaper (Summary, Matched, Unmatched, and Audit Log).")
            st.button(
                "Upload Files",
                type="primary",
                key="reports_empty_upload_btn",
                on_click=_go_to_page,
                args=("Upload Files",),
            )
        return

    summary = _summary()
    total_rows = summary["bank_transaction_count"] + summary["ledger_transaction_count"]
    matched_rows = summary["matched_bank_rows"] + summary["matched_ledger_rows"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Source transaction rows", total_rows)
    c2.metric("Approved transaction rows", matched_rows)
    c3.metric("Items requiring attention", summary["pending_review_groups"] + summary["open_exceptions"] + summary["matching_ambiguities"])

    with st.container(border=True):
        st.markdown("#### Finance reconciliation workpaper")
        st.write("The Excel export includes source transactions, pass-by-pass match evidence, approvals, unmatched records, duplicates, exceptions, extraction quality and reviewer history.")
        excel_bytes = build_excel_report(
            summary=summary,
            bank_transactions=st.session_state.bank_transactions,
            ledger_transactions=st.session_state.ledger_transactions,
            matches=st.session_state.matches,
            exceptions=st.session_state.exceptions,
            review_log=st.session_state.review_log,
            bank_doc=st.session_state.bank_doc,
            ledger_doc=st.session_state.ledger_doc,
            matching_ambiguities=st.session_state.matching_ambiguities,
            pass_summary=st.session_state.pass_summary,
        )
        generated = datetime.now().strftime("%Y%m%d_%H%M")
        filename = f"Fincept_Finance_Workpaper_{generated}.xlsx"
        st.download_button(
            "Download Excel workpaper",
            data=excel_bytes,
            file_name=filename,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            icon="📥",
            use_container_width=True,
        )
        st.caption("The workbook reflects the latest review decisions in this active session. Download again after changing approvals or exception statuses.")

    with st.expander("Workbook contents", expanded=False):
        sheets = [
            ("Executive Summary", "Control totals, activity, review coverage and reporting period."),
            ("Matching Pass Summary", "Counts for each sequential pass, auto-approvals and ambiguity counts."),
            ("Match Register", "Every proposed, manual, approved and rejected match group, tagged with its pass."),
            ("Match Line Details", "Every source transaction attached to every match candidate."),
            ("Bank Transactions", "All extracted bank statement rows and normalized values."),
            ("ERP Transactions", "All extracted ERP rows and normalized values."),
            ("Review Queue", "Items requiring finance action, with current status and comments."),
            ("Exceptions", "Unmatched records, duplicates, amount differences, ambiguities and other exceptions."),
            ("Ambiguous Candidates", "Alternatives the engine refused to guess between."),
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
    for key in [
        "bank_doc", "ledger_doc", "bank_transactions", "ledger_transactions", "matches",
        "matching_ambiguities", "pass_summary", "exceptions", "review_log", "processing_complete",
        "upload_fingerprint", "run_timestamp", "active_report", "manual_match_counter",
        "bank_upload_bytes", "ledger_upload_bytes", "bank_upload_name", "ledger_upload_name",
    ]:
        if key in st.session_state:
            del st.session_state[key]
    st.session_state.bank_transactions = pd.DataFrame()
    st.session_state.ledger_transactions = pd.DataFrame()
    st.session_state.matches = []
    st.session_state.matching_ambiguities = []
    st.session_state.pass_summary = []
    st.session_state.exceptions = []
    st.session_state.review_log = []
    st.session_state.processing_complete = False
    st.session_state.manual_match_counter = 0


def _start_new_reconciliation() -> None:
    # This callback runs before Streamlit rebuilds widgets, so uploader state can be reset safely.
    for widget_key in ("bank_upload", "ledger_upload"):
        if widget_key in st.session_state:
            del st.session_state[widget_key]
    _clear_run()
    st.session_state.active_page = "Upload Files"


def _render_upload_files() -> None:
    _page_heading(
        "Finance operations / New reconciliation",
        "Upload files",
        "Add the bank statement and its corresponding ERP or general-ledger export. Fincept interprets the document layouts automatically; no manual column mapping is required.",
    )
    if not is_configured():
        st.error("Groq is not configured. Add GROQ_API_KEY and GROQ_MODEL in Streamlit Cloud → App settings → Secrets before processing documents.")
    else:
        st.markdown('<div class="status-strip">● AI document interpretation is configured. Groq will identify table structures, transaction fields, date formats and ledger debit/credit conventions.</div>', unsafe_allow_html=True)

    bank_col, ledger_col = st.columns(2, gap="large")
    with bank_col:
        with st.container(border=True):
            st.markdown('<div class="upload-heading"><div class="upload-icon">▤</div>Bank statement</div>', unsafe_allow_html=True)
            st.markdown('<div class="upload-hint">The bank-side source of record. Upload a PDF, Excel workbook or CSV transaction export.</div>', unsafe_allow_html=True)
            bank_file = st.file_uploader("Bank statement file", type=["pdf", "xlsx", "xls", "csv"], key="bank_upload")
            if bank_file is not None:
                st.session_state.bank_upload_bytes = bank_file.getvalue()
                st.session_state.bank_upload_name = bank_file.name
            if st.session_state.get("bank_upload_name"):
                size_kb = len(st.session_state.get("bank_upload_bytes") or b"") / 1024
                st.markdown(f'<div class="file-meta-pill">✓ {st.session_state.bank_upload_name} ({size_kb:.1f} KB) · Ready</div>', unsafe_allow_html=True)
            else:
                st.caption("No bank statement selected.")

    with ledger_col:
        with st.container(border=True):
            st.markdown('<div class="upload-heading"><div class="upload-icon">▥</div>ERP / general ledger</div>', unsafe_allow_html=True)
            st.markdown('<div class="upload-hint">The accounting-side transaction listing. Upload the cash or bank control account export.</div>', unsafe_allow_html=True)
            ledger_file = st.file_uploader("ERP / ledger file", type=["pdf", "xlsx", "xls", "csv"], key="ledger_upload")
            if ledger_file is not None:
                st.session_state.ledger_upload_bytes = ledger_file.getvalue()
                st.session_state.ledger_upload_name = ledger_file.name
            if st.session_state.get("ledger_upload_name"):
                size_kb = len(st.session_state.get("ledger_upload_bytes") or b"") / 1024
                st.markdown(f'<div class="file-meta-pill">✓ {st.session_state.ledger_upload_name} ({size_kb:.1f} KB) · Ready</div>', unsafe_allow_html=True)
            else:
                st.caption("No ERP ledger selected.")

    fingerprint = _payload_fingerprint()
    if st.session_state.processing_complete and fingerprint != st.session_state.upload_fingerprint:
        st.warning("Your selected files differ from the completed reconciliation. Run the analysis again to replace the previous result.")

    st.write("")
    with st.container(border=True):
        left, right = st.columns([1.15, 2.2], vertical_alignment="center")
        with left:
            run_clicked = st.button(
                "Analyze & reconcile",
                type="primary",
                icon="🔄",
                use_container_width=True,
                disabled=(not st.session_state.get("bank_upload_bytes") or not st.session_state.get("ledger_upload_bytes") or not is_configured()),
            )
        with right:
            if st.session_state.get("bank_upload_name") and st.session_state.get("ledger_upload_name"):
                st.markdown("**Both files are ready for analysis.**")
                st.caption(f"{st.session_state.bank_upload_name}  ·  {st.session_state.ledger_upload_name}")
            else:
                st.markdown("**Upload both files to continue.**")
                st.caption("Supported formats: PDF, XLSX, XLS and CSV. Multiple worksheets are interpreted automatically.")
        st.markdown('<div class="small-note">Groq receives the file name, detected headers and a small sample of rows for document interpretation. Only upload financial information your organization authorizes you to process with this AI provider.</div>', unsafe_allow_html=True)

    if run_clicked:
        try:
            bank_name = st.session_state.bank_upload_name
            ledger_name = st.session_state.ledger_upload_name
            bank_bytes = st.session_state.bank_upload_bytes
            ledger_bytes = st.session_state.ledger_upload_bytes
            fingerprint = _payload_fingerprint()
            with st.status("Preparing reconciliation", expanded=True) as status_box:
                st.write("Interpreting the bank statement layout…")
                bank_doc = process_document_bytes(bank_name, bank_bytes, "bank", use_ai=True, require_ai=True)
                st.write("Interpreting the ERP / general-ledger layout…")
                ledger_doc = process_document_bytes(ledger_name, ledger_bytes, "ledger", use_ai=True, require_ai=True)
                shared_warnings = apply_shared_currency(bank_doc, ledger_doc)
                bank_doc["warnings"].extend(shared_warnings)
                ledger_doc["warnings"].extend(shared_warnings)
                bank_transactions = bank_doc["transactions"]
                ledger_transactions = ledger_doc["transactions"]
                if bank_transactions.empty or ledger_transactions.empty:
                    raise ValueError("One of the files did not contain transaction rows. Upload a detailed statement or ledger export rather than a summary-only document.")
                if bank_transactions["signed_amount"].notna().sum() == 0:
                    raise ValueError("No bank transaction amounts could be interpreted. Check the PDF quality or upload an Excel/CSV transaction export.")
                if ledger_transactions["signed_amount"].notna().sum() == 0:
                    raise ValueError("No ERP transaction amounts could be interpreted. Check the ledger export and its debit/credit presentation.")
                st.write("Applying sequential matching Passes 1–4…")
                result = reconcile_detailed(bank_transactions, ledger_transactions, date_tolerance_days=3, max_group_size=4)
                matches = result["matches"]

                st.session_state.bank_doc = bank_doc
                st.session_state.ledger_doc = ledger_doc
                st.session_state.bank_transactions = bank_transactions
                st.session_state.ledger_transactions = ledger_transactions
                st.session_state.matches = matches
                st.session_state.matching_ambiguities = result["ambiguities"]
                st.session_state.pass_summary = result["pass_summary"]
                st.session_state.exceptions = []
                st.session_state.review_log = []
                st.session_state.processing_complete = True
                st.session_state.upload_fingerprint = fingerprint
                st.session_state.run_timestamp = datetime.now(timezone.utc).isoformat()
                for match in matches:
                    if match.get("auto_approved") and match.get("match_pass") == 1:
                        _log(
                            "Automatically approved — strict Pass 1 exact match",
                            match.get("match_id", ""),
                            "Unique same amount, same reference, same date and same currency.",
                            reviewer="Fincept Rule Engine",
                        )
                _refresh_exceptions()
                status_box.update(label="Reconciliation complete", state="complete", expanded=False)
            auto_count = sum(1 for m in matches if m.get("auto_approved"))
            pending_count = sum(1 for m in matches if m.get("status") == "Pending review")
            st.success(f"Completed: {len(bank_transactions)} bank rows and {len(ledger_transactions)} ERP rows extracted. {auto_count} Pass 1 matches auto-approved; {pending_count} match groups sent to finance review; {len(result['ambiguities'])} ambiguities held.")
            st.info("Open Dashboard for the summary, Reconciliation for finance decisions, and Reports to download the Excel workpaper.")
        except Exception as exc:
            st.error(f"Reconciliation could not be completed: {exc}")


# --------------------------------- sidebar ----------------------------------
with st.sidebar:
    st.markdown(
        '<div class="sidebar-brand"><div class="sidebar-mark">⇄</div><div>'
        '<div class="sidebar-name">Fincept</div><div class="sidebar-sub">Finance workspace</div></div></div>',
        unsafe_allow_html=True,
    )
    pages = ["Dashboard", "Upload Files", "Reconciliation", "Reports"]
    page_icons = {"Dashboard": "◫", "Upload Files": "⇧", "Reconciliation": "⇄", "Reports": "▤"}
    active_page = st.radio(
        "WORKSPACE",
        pages,
        key="active_page",
        format_func=lambda value: f"{page_icons[value]}   {value}",
        label_visibility="visible",
    )
    groq_dot = "#36B6AD" if is_configured() else "#E05A5A"
    groq_text = "AI Engine: Ready (Groq)" if is_configured() else "AI Engine: Not configured"
    st.markdown(
        '<div class="sidebar-status"><div class="sidebar-status-title">WORKSPACE STATUS</div>'
        + ('<div class="sidebar-status-copy">● Reconciliation data is loaded in this session.</div>' if st.session_state.processing_complete
           else '<div class="sidebar-status-copy">○ No active reconciliation. Upload files to get started.</div>')
        + f'<div class="sidebar-status-copy"><span class="sidebar-status-dot" style="background:{groq_dot}"></span>{groq_text}</div>'
        + '</div>',
        unsafe_allow_html=True,
    )
    st.button(
        "Start new reconciliation",
        use_container_width=True,
        disabled=not st.session_state.processing_complete,
        on_click=_start_new_reconciliation,
    )
    st.markdown(
        '<div class="sidebar-profile"><div class="sidebar-avatar">FC</div>'
        '<div><div class="sidebar-profile-name">Finance Controller</div>'
        '<div class="sidebar-profile-role">Finance Operations · MVP</div></div></div>',
        unsafe_allow_html=True,
    )

# -------------------------------- app header --------------------------------
st.markdown(
    '<div class="topbar"><div><div class="topbar-kicker">FINANCE OPERATIONS PLATFORM</div>'
    '<div class="topbar-title">Fincept · Bank Reconciliation</div></div>'
    '<div class="topbar-chip">● AI-assisted · Finance-controlled</div></div>',
    unsafe_allow_html=True,
)

if active_page == "Dashboard":
    _render_dashboard()
elif active_page == "Upload Files":
    _render_upload_files()
elif active_page == "Reconciliation":
    _render_reconciliation()
elif active_page == "Reports":
    _render_reports()

st.markdown(
    '<div class="footer-note">Fincept · AI interprets layouts · Python performs all financial calculations · Session-based MVP</div>',
    unsafe_allow_html=True,
)
