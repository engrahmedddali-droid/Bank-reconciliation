"""Automatic document selection, AI column interpretation, and normalization.

The LLM identifies document structure only. Transaction values are parsed and
normalized locally with Decimal arithmetic; no transaction is invented or dropped.
"""
from __future__ import annotations

import re
from typing import Any

import pandas as pd

from ai_engine import infer_transaction_mapping, is_configured
from data_cleaning import (
    CANONICAL_FIELDS,
    normalize_transactions,
    parse_decimal,
    parse_transaction_date,
    suggest_column_mapping,
)
from file_reader import read_uploaded_file

CURRENCY_CODES = {
    "USD", "CAD", "AUD", "NZD", "EUR", "GBP", "JPY", "CHF", "CNY",
    "INR", "PKR", "AED", "SAR", "QAR", "SGD", "HKD", "ZAR", "MXN",
}


def process_document(uploaded_file: Any, source: str, use_ai: bool = True, require_ai: bool = False) -> dict[str, Any]:
    """Read an uploaded file and automatically map it to the canonical schema."""
    name = str(uploaded_file.name)
    content = uploaded_file.getvalue()
    return process_document_bytes(name, content, source, use_ai=use_ai, require_ai=require_ai)


def process_document_bytes(file_name: str, content: bytes, source: str, use_ai: bool = True, require_ai: bool = False) -> dict[str, Any]:
    if source not in {"bank", "ledger"}:
        raise ValueError("Source must be 'bank' or 'ledger'.")

    extracted = read_uploaded_file(file_name, content)
    frame = extracted["dataframe"].copy()
    if frame.empty:
        raise ValueError(f"No transaction rows could be extracted from {file_name}.")

    ai_result: dict[str, Any] = {}
    warnings = list(extracted.get("warnings", []))
    groq_configured = is_configured()
    ai_active = bool(use_ai and groq_configured)
    if require_ai and not groq_configured:
        raise RuntimeError("Groq AI is required for automatic document interpretation. Configure GROQ_API_KEY in Streamlit Cloud → App settings → Secrets.")
    if require_ai and not use_ai:
        raise RuntimeError("This deployment requires AI document interpretation; use_ai cannot be disabled.")
    if ai_active:
        try:
            ai_result = infer_transaction_mapping(
                frame=frame,
                source=source,
                file_name=file_name,
                extra_context=f"Extraction method: {extracted.get('extraction_method', '')}; rows: {len(frame)}",
            )
        except Exception as exc:
            if require_ai:
                raise RuntimeError(f"Groq could not interpret {file_name}. Check your API key, model setting and Groq service status. Details: {type(exc).__name__}: {exc}") from exc
            warnings.append(f"Groq automatic mapping was unavailable; local automatic detection was used instead ({type(exc).__name__}: {exc}).")
            ai_result = {}
    else:
        if not groq_configured:
            warnings.append("Groq API is not configured. Header-based automatic detection was used; add GROQ_API_KEY to enable AI interpretation of unfamiliar layouts.")
        else:
            warnings.append("Groq AI interpretation was not requested. Local automatic detection was used instead.")

    mapping, mapping_warnings = _validate_and_complete_mapping(frame, ai_result.get("mapping") or {}, source)
    warnings.extend(mapping_warnings)

    if not mapping.get("Transaction Date"):
        raise ValueError(
            f"AI could not identify a reliable transaction-date column in {file_name}. "
            "Try a PDF with selectable text or an Excel/CSV export containing transaction dates."
        )
    if not any(mapping.get(field) for field in ("Debit", "Credit", "Amount")):
        raise ValueError(
            f"AI could not identify a debit, credit, or amount column in {file_name}. "
            "The file may be a summary report rather than a transaction listing."
        )

    dayfirst_value = ai_result.get("dayfirst")
    dayfirst = dayfirst_value if isinstance(dayfirst_value, bool) else False
    currency = _validated_currency(ai_result.get("default_currency"))
    if not currency:
        currency = _infer_currency_from_document(frame, file_name)
    if not currency:
        currency = "UNSPECIFIED"
        warnings.append("Currency was not stated clearly in the file. Transactions are retained but cross-currency matching is blocked until currency can be established.")

    ledger_debit_increases_cash = ai_result.get("ledger_debit_increases_cash")
    if not isinstance(ledger_debit_increases_cash, bool):
        ledger_debit_increases_cash = True
        if source == "ledger":
            warnings.append("Ledger debit/credit convention was not explicit. The standard cash/bank asset convention (debit increases cash) was applied.")

    normalized = normalize_transactions(
        frame,
        mapping,
        source,
        ledger_debit_increases_cash=ledger_debit_increases_cash,
        dayfirst=dayfirst,
        default_currency=currency,
    )

    valid_dates = int(normalized["transaction_date"].notna().sum()) if not normalized.empty else 0
    valid_amounts = int(normalized["signed_amount"].notna().sum()) if not normalized.empty else 0
    row_count = len(normalized)
    date_rate = valid_dates / row_count if row_count else 0.0
    amount_rate = valid_amounts / row_count if row_count else 0.0

    if valid_dates < row_count:
        warnings.append(f"{row_count - valid_dates} of {row_count} rows have no parseable transaction date. They remain visible and are not silently discarded.")
    if valid_amounts < row_count:
        warnings.append(f"{row_count - valid_amounts} of {row_count} rows have no parseable transaction amount. They remain visible and are excluded from amount matching.")
    if amount_rate < 0.8:
        warnings.append("Fewer than 80% of rows produced valid monetary amounts. Review the original document; the selected table may not be the transaction table.")
    if date_rate < 0.8:
        warnings.append("Fewer than 80% of rows produced valid dates. Review the source document and date interpretation.")

    confidence = ai_result.get("confidence")
    if not isinstance(confidence, (int, float)):
        confidence = 45 if not ai_active or not ai_result else 60
    confidence = max(0, min(100, int(confidence)))
    if amount_rate < 0.8 or date_rate < 0.8:
        confidence = min(confidence, 55)

    mapping_summary = []
    for field in CANONICAL_FIELDS:
        col = mapping.get(field)
        if col:
            mapping_summary.append({"field": field, "column": col})

    return {
        "file_name": file_name,
        "source": source,
        "raw_frame": frame,
        "transactions": normalized,
        "mapping": mapping,
        "mapping_summary": mapping_summary,
        "mapping_source": "Groq AI" if ai_result else "Automatic fallback",
        "mapping_confidence": confidence,
        "mapping_reasoning": str(ai_result.get("reasoning") or "Automatic column interpretation based on document headers and representative values."),
        "selected_sheet": extracted.get("selected_sheet"),
        "extraction_method": extracted.get("extraction_method"),
        "row_count": row_count,
        "valid_date_rate": round(date_rate * 100, 1),
        "valid_amount_rate": round(amount_rate * 100, 1),
        "currency": currency,
        "warnings": warnings + [str(x) for x in (ai_result.get("warnings") or []) if str(x).strip()],
    }


def apply_shared_currency(bank_doc: dict[str, Any], ledger_doc: dict[str, Any]) -> list[str]:
    """Propagate one clearly established currency to the other source, if safe."""
    warnings: list[str] = []
    bank_ccy = bank_doc.get("currency", "UNSPECIFIED")
    ledger_ccy = ledger_doc.get("currency", "UNSPECIFIED")
    if bank_ccy == ledger_ccy:
        return warnings
    if bank_ccy == "UNSPECIFIED" and ledger_ccy != "UNSPECIFIED":
        bank_doc["transactions"].loc[:, "currency"] = ledger_ccy
        bank_doc["currency"] = ledger_ccy
        warnings.append(f"Bank statement currency was not shown; {ledger_ccy} from the ledger was applied to the bank rows for matching.")
    elif ledger_ccy == "UNSPECIFIED" and bank_ccy != "UNSPECIFIED":
        ledger_doc["transactions"].loc[:, "currency"] = bank_ccy
        ledger_doc["currency"] = bank_ccy
        warnings.append(f"Ledger currency was not shown; {bank_ccy} from the bank statement was applied to the ledger rows for matching.")
    else:
        warnings.append(f"The documents indicate different currencies ({bank_ccy} vs {ledger_ccy}). Cross-currency matches will not be suggested.")
    return warnings


def _validate_and_complete_mapping(frame: pd.DataFrame, ai_mapping: dict[str, Any], source: str) -> tuple[dict[str, str | None], list[str]]:
    columns = [str(c) for c in frame.columns if not str(c).startswith("_")]
    by_lower = {c.strip().lower(): c for c in columns}
    heuristics = suggest_column_mapping(columns)
    mapping: dict[str, str | None] = {}
    warnings: list[str] = []

    for field in CANONICAL_FIELDS:
        value = ai_mapping.get(field)
        if isinstance(value, str):
            value = value.strip()
            value = by_lower.get(value.lower(), value)
        else:
            value = None
        if value not in columns:
            value = heuristics.get(field)
            if value:
                warnings.append(f"The {field.lower()} field was completed using local header detection because AI did not return a valid column name.")
        if value and _looks_like_balance_column(value) and field in {"Debit", "Credit", "Amount"}:
            warnings.append(f"The column '{value}' looks like a running/opening/closing balance and was not treated as a transaction amount.")
            value = None
        mapping[field] = value

    if mapping.get("Debit") and mapping.get("Credit") and mapping["Debit"] == mapping["Credit"]:
        warnings.append("The same source column was proposed for both debit and credit; both were cleared to avoid inventing cash direction.")
        mapping["Debit"] = None
        mapping["Credit"] = None

    # Flow labels describe cash direction, not journal debit/credit labels.
    debit_name = (mapping.get("Debit") or "").lower()
    credit_name = (mapping.get("Credit") or "").lower()
    out_terms = ("money out", "paid out", "cash out", "withdrawal", "withdrawals")
    in_terms = ("money in", "paid in", "cash in", "deposit", "deposits", "receipt", "receipts")
    should_swap = False
    if source == "ledger":
        should_swap = any(term in debit_name for term in out_terms) and any(term in credit_name for term in in_terms)
    elif source == "bank":
        should_swap = any(term in debit_name for term in in_terms) and any(term in credit_name for term in out_terms)
    if should_swap:
        mapping["Debit"], mapping["Credit"] = mapping["Credit"], mapping["Debit"]
        warnings.append("Cash In/Out columns were translated into the correct accounting debit/credit direction for the selected source automatically.")

    if not mapping.get("Transaction Date"):
        mapping["Transaction Date"] = _detect_date_column(frame)
    if not mapping.get("Description"):
        mapping["Description"] = _detect_text_column(frame, excluded=set(mapping.values()))
    return mapping, warnings


def _looks_like_balance_column(name: str) -> bool:
    clean = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
    return any(word in clean for word in ("balance", "available balance", "ledger balance", "running total"))


def _detect_date_column(frame: pd.DataFrame) -> str | None:
    best_column = None
    best_rate = 0.0
    for col in frame.columns:
        if str(col).startswith("_"):
            continue
        sample = frame[col].dropna().head(12)
        if sample.empty:
            continue
        rate = sum(parse_transaction_date(x, dayfirst=False) is not None for x in sample) / len(sample)
        name_hint = any(w in str(col).lower() for w in ("date", "posting", "trans", "value"))
        score = rate + (0.25 if name_hint else 0)
        if score > best_rate:
            best_rate, best_column = score, str(col)
    return best_column if best_rate >= 0.55 else None


def _detect_text_column(frame: pd.DataFrame, excluded: set[str]) -> str | None:
    best = None
    best_score = -1.0
    for col in frame.columns:
        name = str(col)
        if name.startswith("_") or name in excluded:
            continue
        values = frame[col].dropna().head(12).astype(str)
        if values.empty:
            continue
        avg_len = sum(len(x) for x in values) / len(values)
        non_numeric = sum(not _is_numeric_like(x) for x in values) / len(values)
        score = avg_len * non_numeric
        if any(w in name.lower() for w in ("description", "narration", "memo", "details", "payee", "particular")):
            score += 50
        if score > best_score:
            best_score, best = score, name
    return best if best_score >= 4 else None


def _is_numeric_like(value: str) -> bool:
    text = value.strip().replace(",", "").replace("$", "").replace("£", "").replace("€", "")
    try:
        float(text)
        return True
    except Exception:
        return False


def _validated_currency(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    code = value.strip().upper()
    return code if code in CURRENCY_CODES else None


def _infer_currency_from_document(frame: pd.DataFrame, file_name: str) -> str | None:
    sample = " ".join([file_name] + [str(c) for c in frame.columns])
    sample += " " + " ".join(str(x) for x in frame.head(8).astype(str).to_numpy().ravel())
    upper = sample.upper()
    if "USD" in upper or "$" in sample or "US DOLLAR" in upper:
        return "USD"
    for symbol, code in (("£", "GBP"), ("€", "EUR"), ("₹", "INR"), ("₨", "PKR")):
        if symbol in sample:
            return code
    for code in CURRENCY_CODES:
        if re.search(rf"\b{code}\b", upper):
            return code
    return None
