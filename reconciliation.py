"""Deterministic transaction matching. Groq is not used for financial decisions."""
from __future__ import annotations

from decimal import Decimal
from datetime import date
from itertools import combinations
from typing import Any

from rapidfuzz import fuzz


def _date_gap(a: date | None, b: date | None) -> int | None:
    if not a or not b:
        return None
    return abs((a - b).days)


def _text(value: Any) -> str:
    return str(value or "").strip().lower()


def _score(bank: dict, ledger: dict) -> tuple[float, dict]:
    amount_match = bank.get("signed_amount") is not None and bank.get("signed_amount") == ledger.get("signed_amount")
    date_gap = _date_gap(bank.get("transaction_date"), ledger.get("transaction_date"))
    ref_a, ref_b = _text(bank.get("reference_number")), _text(ledger.get("reference_number"))
    ref_match = bool(ref_a and ref_b and ref_a == ref_b)
    desc_similarity = fuzz.token_sort_ratio(_text(bank.get("description")), _text(ledger.get("description")))
    date_score = 0 if date_gap is None else max(0, 1 - date_gap / 8)
    components = {
        "amount_agreement": 1.0 if amount_match else 0.0,
        "date_agreement": date_score,
        "date_difference_days": date_gap,
        "reference_agreement": 1.0 if ref_match else 0.0,
        "description_similarity": round(desc_similarity / 100, 3),
    }
    score = 45 * components["amount_agreement"] + 20 * date_score + 20 * components["reference_agreement"] + 15 * components["description_similarity"]
    return round(score, 1), components


def _confidence(score: float) -> str:
    if score >= 85:
        return "High confidence"
    if score >= 70:
        return "Medium confidence"
    if score >= 50:
        return "Low confidence"
    return "Manual investigation required"


def _candidate(bank: dict, ledger: dict, score: float, evidence: dict, match_type: str) -> dict:
    return {
        "match_id": f"M-{bank['transaction_id']}-{ledger['transaction_id']}",
        "bank_ids": [bank["transaction_id"]],
        "ledger_ids": [ledger["transaction_id"]],
        "match_type": match_type,
        "confidence_score": score,
        "confidence_category": _confidence(score),
        "evidence": evidence,
        "status": "Pending review",
        "reviewer_comment": "",
        "ai_explanation": "",
    }


def reconcile(
    bank_transactions,
    ledger_transactions,
    date_tolerance_days: int = 3,
    max_group_size: int = 3,
    candidate_limit: int = 18,
) -> list[dict]:
    """Suggest unique transaction groups while permitting review before approval.

    Exact amount equality and currency agreement are hard requirements for all
    generated suggestions. A suggestion is never an approval.
    """
    bank_rows = bank_transactions.to_dict("records") if hasattr(bank_transactions, "to_dict") else list(bank_transactions)
    ledger_rows = ledger_transactions.to_dict("records") if hasattr(ledger_transactions, "to_dict") else list(ledger_transactions)
    bank_rows = [r for r in bank_rows if r.get("signed_amount") is not None]
    ledger_rows = [r for r in ledger_rows if r.get("signed_amount") is not None]
    suggestions: list[dict] = []
    used_bank: set[str] = set()
    used_ledger: set[str] = set()

    # One-to-one suggestions, strongest first. Amount and currency are hard gates.
    pairs = []
    for bank in bank_rows:
        for ledger in ledger_rows:
            if bank.get("currency") in (None, "", "UNSPECIFIED") or ledger.get("currency") in (None, "", "UNSPECIFIED"):
                continue
            if bank.get("currency") != ledger.get("currency"):
                continue
            if bank.get("signed_amount") != ledger.get("signed_amount"):
                continue
            gap = _date_gap(bank.get("transaction_date"), ledger.get("transaction_date"))
            if gap is not None and gap > date_tolerance_days:
                continue
            score, evidence = _score(bank, ledger)
            exact = gap == 0 and (
                (evidence["reference_agreement"] == 1.0) or evidence["description_similarity"] >= 0.99
            )
            pairs.append((score, bank, ledger, evidence, "Exact" if exact else "Fuzzy / date tolerance"))
    pairs.sort(key=lambda x: x[0], reverse=True)
    for score, bank, ledger, evidence, kind in pairs:
        bid, lid = bank["transaction_id"], ledger["transaction_id"]
        if bid in used_bank or lid in used_ledger:
            continue
        evidence = {**evidence, "amounts_equal": True, "currency_equal": True}
        suggestions.append(_candidate(bank, ledger, score, evidence, kind))
        used_bank.add(bid)
        used_ledger.add(lid)

    # One bank transaction -> multiple ledger rows.
    if max_group_size >= 2:
        for bank in bank_rows:
            bid = bank["transaction_id"]
            if bid in used_bank:
                continue
            pool = [r for r in ledger_rows if r["transaction_id"] not in used_ledger
                    and bank.get("currency") not in (None, "", "UNSPECIFIED")
                    and r.get("currency") == bank.get("currency")
                    and _within_date(r, bank, date_tolerance_days)]
            pool = sorted(pool, key=lambda r: _date_gap(r.get("transaction_date"), bank.get("transaction_date")) or 0)[:candidate_limit]
            found = None
            for size in range(2, min(max_group_size, len(pool)) + 1):
                for group in combinations(pool, size):
                    if sum((r["signed_amount"] for r in group), Decimal("0")) == bank["signed_amount"]:
                        found = group
                        break
                if found:
                    break
            if found:
                group_ids = [r["transaction_id"] for r in found]
                suggestions.append({
                    "match_id": f"M-{bid}-GROUP-{'-'.join(group_ids)}",
                    "bank_ids": [bid], "ledger_ids": group_ids,
                    "match_type": "One-to-many",
                    "confidence_score": 95.0,
                    "confidence_category": "High confidence",
                    "evidence": {"combination_total_agreement": True, "bank_amount": str(bank["signed_amount"]),
                                 "ledger_group_total": str(sum((r["signed_amount"] for r in found), Decimal("0"))),
                                 "date_tolerance_days": date_tolerance_days, "currency_equal": True},
                    "status": "Pending review", "reviewer_comment": "", "ai_explanation": "",
                })
                used_bank.add(bid)
                used_ledger.update(group_ids)

    # Multiple bank rows -> one ledger transaction.
    if max_group_size >= 2:
        for ledger in ledger_rows:
            lid = ledger["transaction_id"]
            if lid in used_ledger:
                continue
            pool = [r for r in bank_rows if r["transaction_id"] not in used_bank
                    and ledger.get("currency") not in (None, "", "UNSPECIFIED")
                    and r.get("currency") == ledger.get("currency")
                    and _within_date(r, ledger, date_tolerance_days)]
            pool = sorted(pool, key=lambda r: _date_gap(r.get("transaction_date"), ledger.get("transaction_date")) or 0)[:candidate_limit]
            found = None
            for size in range(2, min(max_group_size, len(pool)) + 1):
                for group in combinations(pool, size):
                    if sum((r["signed_amount"] for r in group), Decimal("0")) == ledger["signed_amount"]:
                        found = group
                        break
                if found:
                    break
            if found:
                group_ids = [r["transaction_id"] for r in found]
                suggestions.append({
                    "match_id": f"M-GROUP-{'-'.join(group_ids)}-{lid}",
                    "bank_ids": group_ids, "ledger_ids": [lid],
                    "match_type": "Many-to-one",
                    "confidence_score": 95.0,
                    "confidence_category": "High confidence",
                    "evidence": {"combination_total_agreement": True,
                                 "bank_group_total": str(sum((r["signed_amount"] for r in found), Decimal("0"))),
                                 "ledger_amount": str(ledger["signed_amount"]),
                                 "date_tolerance_days": date_tolerance_days, "currency_equal": True},
                    "status": "Pending review", "reviewer_comment": "", "ai_explanation": "",
                })
                used_ledger.add(lid)
                used_bank.update(group_ids)

    return suggestions


def _within_date(transaction: dict, reference: dict, tolerance: int) -> bool:
    gap = _date_gap(transaction.get("transaction_date"), reference.get("transaction_date"))
    return gap is None or gap <= tolerance


def validate_match_group(bank_rows: list[dict], ledger_rows: list[dict]) -> tuple[bool, str]:
    """Validate a manual group: non-empty sides, equal totals, one currency."""
    if not bank_rows or not ledger_rows:
        return False, "Select at least one bank transaction and one ledger transaction."
    currencies = {r.get("currency") for r in bank_rows + ledger_rows}
    if len(currencies) != 1:
        return False, "Transactions in different currencies cannot be matched."
    if not currencies or None in currencies or "" in currencies or "UNSPECIFIED" in currencies:
        return False, "Currency is missing. Map the currency column or set an explicit default currency before matching."
    if any(r.get("signed_amount") is None for r in bank_rows + ledger_rows):
        return False, "Every selected transaction must have a valid amount."
    bank_total = sum((r["signed_amount"] for r in bank_rows), Decimal("0"))
    ledger_total = sum((r["signed_amount"] for r in ledger_rows), Decimal("0"))
    if bank_total != ledger_total:
        return False, f"Totals do not agree (bank {bank_total}; ledger {ledger_total})."
    return True, f"Totals agree: {bank_total} {next(iter(currencies))}."
