"""Column mapping and normalization for bank and accounting transactions."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import date, datetime
import re
from typing import Any

import pandas as pd
from dateutil import parser as date_parser

CANONICAL_FIELDS = [
    "Transaction Date", "Value Date", "Description", "Reference Number",
    "Debit", "Credit", "Amount", "Currency", "Transaction Type",
]
NONE_OPTION = "— Not mapped —"

FIELD_SYNONYMS = {
    "Transaction Date": ["date", "transaction date", "posting date", "entry date", "txn date", "trans date", "book date", "business date"],
    "Value Date": ["value date", "value dt", "valuedate"],
    "Description": ["description", "narration", "details", "particulars", "transaction details", "remarks", "payee", "beneficiary"],
    "Reference Number": ["reference", "reference number", "ref", "ref no", "reference no", "cheque no", "transaction id", "txn id"],
    "Debit": ["debit", "withdrawal", "withdrawals", "debit amount", "paid out", "money out", "cash out", "dr"],
    "Credit": ["credit", "deposit", "deposits", "credit amount", "paid in", "money in", "cash in", "cr"],
    "Amount": ["amount", "transaction amount", "value", "net amount", "txn amount"],
    "Currency": ["currency", "ccy", "curr"],
    "Transaction Type": ["type", "transaction type", "dr/cr", "debit/credit", "direction"],
}


def suggest_column_mapping(columns: list[str]) -> dict[str, str | None]:
    """Suggest source columns using normalized names and simple token matches."""
    normalized = {str(c): re.sub(r"[^a-z0-9]+", " ", str(c).lower()).strip() for c in columns}
    result: dict[str, str | None] = {}
    used: set[str] = set()
    for field, synonyms in FIELD_SYNONYMS.items():
        found = None
        for column, clean in normalized.items():
            if column in used:
                continue
            if clean in synonyms:
                found = column
                break
        if found is None:
            for column, clean in normalized.items():
                if column in used:
                    continue
                if any(s in clean.split() for s in synonyms):
                    found = column
                    break
        result[field] = found
        if found is not None:
            used.add(found)
    return result


def parse_decimal(value: Any) -> Decimal | None:
    """Parse common financial number formats without binary float arithmetic."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int,)):
        return Decimal(value)
    if isinstance(value, float):
        # Convert via string to avoid importing the float's binary expansion.
        return Decimal(str(value))
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null", "-", "—"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.replace("(", "").replace(")", "")
    text = text.replace("PKR", "").replace("USD", "").replace("Rs.", "").replace("Rs", "")
    text = text.replace("$", "").replace("€", "").replace("£", "").replace("₹", "")
    text = text.replace(" ", "").replace("'", "")
    if text.endswith("-"):
        negative = True
        text = text[:-1]
    # If both separators occur, the last one is treated as the decimal separator.
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        parts = text.split(",")
        if len(parts[-1]) in (1, 2):
            text = "".join(parts[:-1]) + "." + parts[-1]
        else:
            text = "".join(parts)
    try:
        amount = Decimal(text)
        return -amount if negative else amount
    except (InvalidOperation, ValueError):
        return None


def parse_transaction_date(value: Any, dayfirst: bool = True) -> date | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date_parser.parse(str(value).strip(), dayfirst=dayfirst, fuzzy=False).date()
    except (ValueError, TypeError, OverflowError):
        return None


def _safe_text(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def normalize_transactions(
    frame: pd.DataFrame,
    mapping: dict[str, str | None],
    source: str,
    ledger_debit_increases_cash: bool = True,
    dayfirst: bool = True,
    default_currency: str = "",
) -> pd.DataFrame:
    """Convert a mapped source table to the common signed transaction structure.

    Positive signed_amount means cash increases; negative means cash decreases.
    Bank credits are positive and debits are negative. For ledgers, the debit/credit
    rule is controlled by ledger_debit_increases_cash.
    """
    if frame is None or frame.empty:
        return pd.DataFrame(columns=_canonical_output_columns())

    rows: list[dict[str, Any]] = []
    for position, (_, original) in enumerate(frame.iterrows(), start=1):
        def val(field: str) -> Any:
            col = mapping.get(field)
            return original.get(col) if col and col in frame.columns else None

        txn_date = parse_transaction_date(val("Transaction Date"), dayfirst)
        value_date = parse_transaction_date(val("Value Date"), dayfirst)
        debit = parse_decimal(val("Debit"))
        credit = parse_decimal(val("Credit"))
        amount_value = parse_decimal(val("Amount"))
        txn_type = _safe_text(val("Transaction Type")).lower()

        if debit is not None or credit is not None:
            debit_value = debit or Decimal("0")
            credit_value = credit or Decimal("0")
            if source.lower() == "bank":
                signed = credit_value - debit_value
            else:
                signed = debit_value - credit_value if ledger_debit_increases_cash else credit_value - debit_value
        elif amount_value is not None:
            signed = amount_value
            if txn_type:
                is_debit = any(word in txn_type for word in ["debit", "withdraw", "payment", "dr"])
                is_credit = any(word in txn_type for word in ["credit", "deposit", "receipt", "cr"])
                if is_debit:
                    if source.lower() == "ledger" and ledger_debit_increases_cash:
                        signed = abs(signed)
                    else:
                        signed = -abs(signed)
                elif is_credit:
                    if source.lower() == "ledger" and ledger_debit_increases_cash:
                        signed = -abs(signed)
                    else:
                        signed = abs(signed)
        else:
            signed = None

        # Preserve source-specific hidden metadata when supplied by file_reader.
        source_file = _safe_text(original.get("_source_file"))
        source_row = original.get("_source_row", position)
        warning = _safe_text(original.get("_extraction_warning"))
        description = _safe_text(val("Description"))
        reference = _safe_text(val("Reference Number"))
        currency = _safe_text(val("Currency")).upper() or _safe_text(default_currency).upper() or "UNSPECIFIED"

        rows.append({
            "transaction_id": f"{source.lower()}-{source_row}-{position}",
            "source": source,
            "source_file": source_file,
            "source_row": source_row,
            "transaction_date": txn_date,
            "value_date": value_date,
            "description": description,
            "reference_number": reference,
            "currency": currency,
            "debit": debit,
            "credit": credit,
            "signed_amount": signed,
            "transaction_type": _safe_text(val("Transaction Type")),
            "extraction_warning": warning,
            "original_data": {str(k): _json_safe(v) for k, v in original.to_dict().items()},
        })

    result = pd.DataFrame(rows, columns=_canonical_output_columns())
    result["is_duplicate"] = identify_duplicates(result)
    return result


def _canonical_output_columns() -> list[str]:
    return [
        "transaction_id", "source", "source_file", "source_row", "transaction_date",
        "value_date", "description", "reference_number", "currency", "debit",
        "credit", "signed_amount", "transaction_type", "extraction_warning",
        "original_data", "is_duplicate",
    ]


def _json_safe(value: Any) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value.item() if hasattr(value, "item") else value


def identify_duplicates(frame: pd.DataFrame) -> list[bool]:
    """Flag every row in a duplicate-looking group; do not remove any row."""
    keys: list[tuple[Any, ...] | None] = []
    counts: dict[tuple[Any, ...], int] = {}
    for _, row in frame.iterrows():
        amount = row.get("signed_amount")
        if amount is None or pd.isna(amount):
            keys.append(None)
            continue
        key = (
            row.get("transaction_date"), amount, row.get("currency"),
            str(row.get("reference_number") or "").strip().lower(),
            str(row.get("description") or "").strip().lower(),
        )
        keys.append(key)
        counts[key] = counts.get(key, 0) + 1
    return [key is not None and counts.get(key, 0) > 1 for key in keys]


def display_transactions(frame: pd.DataFrame) -> pd.DataFrame:
    """Return a display-safe copy with dates and Decimal amounts as readable strings."""
    if frame is None or frame.empty:
        return pd.DataFrame()
    output = frame.drop(columns=["original_data"], errors="ignore").copy()
    for col in ["transaction_date", "value_date"]:
        if col in output.columns:
            output[col] = output[col].apply(lambda x: x.isoformat() if x else "")
    for col in ["signed_amount", "debit", "credit"]:
        if col in output.columns:
            output[col] = output[col].apply(lambda x: format(x, "f") if isinstance(x, Decimal) else ("" if x is None else str(x)))
    return output
