"""Build and update reconciliation exceptions."""
from __future__ import annotations

from decimal import Decimal
from typing import Any
from rapidfuzz import fuzz


def build_exceptions(
    bank_transactions,
    ledger_transactions,
    matches: list[dict],
    date_tolerance_days: int = 3,
    matching_ambiguities: list[dict] | None = None,
) -> list[dict]:
    approved_ids = {"bank": set(), "ledger": set()}
    suggested_ids = {"bank": set(), "ledger": set()}
    for match in matches:
        for bid in match.get("bank_ids", []):
            if match.get("status") == "Approved":
                approved_ids["bank"].add(bid)
            elif match.get("status") == "Pending review":
                suggested_ids["bank"].add(bid)
        for lid in match.get("ledger_ids", []):
            if match.get("status") == "Approved":
                approved_ids["ledger"].add(lid)
            elif match.get("status") == "Pending review":
                suggested_ids["ledger"].add(lid)

    matching_ambiguities = matching_ambiguities or []
    # If a finance reviewer later resolves an ambiguous group with a manual
    # approved match, remove the now-allocated IDs from that ambiguity item.
    active_ambiguities = []
    for original in matching_ambiguities:
        item = dict(original)
        item["bank_ids"] = [str(x) for x in item.get("bank_ids", []) if x not in approved_ids["bank"]]
        item["ledger_ids"] = [str(x) for x in item.get("ledger_ids", []) if x not in approved_ids["ledger"]]
        if item["bank_ids"] and item["ledger_ids"]:
            active_ambiguities.append(item)
    matching_ambiguities = active_ambiguities
    ambiguous_ids = {
        "bank": {str(x) for item in matching_ambiguities for x in item.get("bank_ids", [])},
        "ledger": {str(x) for item in matching_ambiguities for x in item.get("ledger_ids", [])},
    }

    exceptions: list[dict] = []
    for source, frame in [("bank", bank_transactions), ("ledger", ledger_transactions)]:
        rows = frame.to_dict("records") if hasattr(frame, "to_dict") else list(frame)
        for row in rows:
            txn_id = row.get("transaction_id")
            if txn_id in approved_ids[source] or str(txn_id) in ambiguous_ids[source]:
                continue
            if row.get("is_duplicate"):
                category = "Possible duplicate"
                explanation = "A transaction with the same date, amount, currency, reference and description appears more than once in this source."
                resolution = "Compare the original statement/ledger and determine whether this is a true duplicate."
                status = "Pending"
            elif row.get("extraction_warning"):
                category = "Possible extraction error"
                explanation = "The source file contains an extraction warning; the transaction values may need verification."
                resolution = "Compare this row with the original PDF or workbook before approving a match."
                status = "Pending"
            elif row.get("signed_amount") is None:
                category = "Missing or invalid amount"
                explanation = "No valid amount was produced from the selected column mapping."
                resolution = "Correct the amount mapping or source data and normalize again."
                status = "Pending"
            elif txn_id in suggested_ids[source]:
                continue
            else:
                category, explanation, resolution = _classify_unmatched(row)
                status = "Pending"
            exceptions.append({
                "exception_id": f"E-{txn_id}", "source": source.upper(),
                "transaction_id": txn_id, "transaction_date": row.get("transaction_date"),
                "description": row.get("description"), "reference_number": row.get("reference_number"),
                "amount": row.get("signed_amount"), "currency": row.get("currency"), "difference": None,
                "category": category, "suggested_explanation": explanation,
                "suggested_resolution": resolution, "review_status": status,
                "reviewer_comment": "",
            })

    # Explicitly surface pass-level ambiguity instead of silently selecting a pair/group.
    for item in matching_ambiguities:
        bank_ids = [str(x) for x in item.get("bank_ids", [])]
        ledger_ids = [str(x) for x in item.get("ledger_ids", [])]
        exceptions.append({
            "exception_id": item.get("ambiguity_id", f"E-AMB-{len(exceptions)+1}"),
            "source": "BANK ↔ LEDGER",
            "transaction_id": f"Bank: {', '.join(bank_ids)} | ERP: {', '.join(ledger_ids)}",
            "transaction_date": None,
            "description": item.get("ambiguity_type", "Ambiguous matching candidates"),
            "reference_number": "",
            "amount": None,
            "currency": "",
            "difference": None,
            "category": "Ambiguous matching candidates",
            "suggested_explanation": item.get("explanation", "More than one possible counterpart or combination exists."),
            "suggested_resolution": "Compare the source documents and candidate combinations. Select the correct counterpart manually; do not allow one transaction to be allocated more than once.",
            "review_status": "Pending",
            "reviewer_comment": "",
            "match_pass": item.get("match_pass"),
            "pass_label": item.get("pass_label", ""),
            "candidate_details": item.get("candidate_pairs", item.get("candidate_groups", [])),
        })

    # Surface likely amount/date discrepancies separately from ordinary unmatched rows.
    # These are exception candidates only; they are never treated as match suggestions.
    bank_rows = bank_transactions.to_dict("records") if hasattr(bank_transactions, "to_dict") else list(bank_transactions)
    ledger_rows = ledger_transactions.to_dict("records") if hasattr(ledger_transactions, "to_dict") else list(ledger_transactions)
    already_approved_bank = approved_ids["bank"]
    already_approved_ledger = approved_ids["ledger"]
    emitted_pairs: set[tuple[str, str]] = set()
    for b in bank_rows:
        if (b.get("transaction_id") in already_approved_bank or b.get("transaction_id") in suggested_ids["bank"]
                or str(b.get("transaction_id")) in ambiguous_ids["bank"] or b.get("signed_amount") is None):
            continue
        best = None
        for l in ledger_rows:
            if (l.get("transaction_id") in already_approved_ledger or l.get("transaction_id") in suggested_ids["ledger"]
                    or str(l.get("transaction_id")) in ambiguous_ids["ledger"] or l.get("signed_amount") is None):
                continue
            if b.get("currency") != l.get("currency"):
                continue
            bd, ld = b.get("transaction_date"), l.get("transaction_date")
            gap = abs((bd - ld).days) if bd and ld else None
            ref_b, ref_l = str(b.get("reference_number") or "").strip().lower(), str(l.get("reference_number") or "").strip().lower()
            desc_score = fuzz.token_sort_ratio(str(b.get("description") or ""), str(l.get("description") or ""))
            same_ref = bool(ref_b and ref_l and ref_b == ref_l)
            if gap is not None and gap > max(date_tolerance_days, 1) and gap > 30:
                continue
            if not same_ref and desc_score < 78:
                continue
            pair = (b.get("transaction_id"), l.get("transaction_id"))
            if pair in emitted_pairs:
                continue
            amount_difference = b["signed_amount"] - l["signed_amount"]
            if amount_difference == 0 and (gap is None or gap <= date_tolerance_days):
                continue
            score = (100 if same_ref else desc_score) + (0 if gap is None else max(0, 30-gap))
            if best is None or score > best[0]:
                best = (score, l, amount_difference, gap, same_ref, desc_score)
        if best is not None:
            _, l, difference, gap, same_ref, desc_score = best
            pair = (b.get("transaction_id"), l.get("transaction_id"))
            emitted_pairs.add(pair)
            same_sign = (b["signed_amount"] >= 0 and l["signed_amount"] >= 0) or (b["signed_amount"] <= 0 and l["signed_amount"] <= 0)
            category = "Possible partial payment" if same_sign and abs(b["signed_amount"]) != abs(l["signed_amount"]) else ("Amount difference" if (gap is None or gap <= date_tolerance_days) else "Date difference")
            exceptions.append({
                "exception_id": f"E-DIFF-{b.get('transaction_id')}-{l.get('transaction_id')}",
                "source": "BANK ↔ LEDGER",
                "transaction_id": f"{b.get('transaction_id')} | {l.get('transaction_id')}",
                "transaction_date": b.get("transaction_date"),
                "description": f"Bank: {b.get('description', '')} | Ledger: {l.get('description', '')}",
                "reference_number": b.get("reference_number") or l.get("reference_number"),
                "amount": b.get("signed_amount"), "currency": b.get("currency"),
                "difference": difference, "category": category,
                "suggested_explanation": (
                    f"Potential counterpart found, but signed amounts differ by {difference}. "
                    f"Reference agreement: {same_ref}; description similarity: {desc_score}%; date gap: {gap if gap is not None else 'unknown'} day(s)."
                ),
                "suggested_resolution": "Compare source documents, confirm whether this is a partial payment, amount discrepancy or separate transaction, and document the resolution. Do not post an adjustment automatically.",
                "review_status": "Pending", "reviewer_comment": "",
            })

    return exceptions


def _classify_unmatched(row: dict[str, Any]) -> tuple[str, str, str]:
    description = str(row.get("description") or "").lower()
    if any(x in description for x in ["bank charge", "service charge", "commission", "fee"]):
        return "Bank charges", "Description may indicate a bank fee or service charge.", "Confirm the charge against the bank tariff and decide whether an accounting entry is required."
    if "interest" in description:
        return "Interest received", "Description may indicate an interest credit or charge.", "Confirm the nature and period of the interest transaction."
    if any(x in description for x in ["reversal", "reversed", "return", "returned"]):
        return "Reversed transaction", "Description may indicate a reversal or returned transaction.", "Locate the original transaction and verify both sides of the reversal."
    if not str(row.get("reference_number") or "").strip():
        return "Missing reference", "The transaction does not contain a mapped reference number.", "Use the description, counterparty and source document to trace the transaction; do not infer a reference."
    if str(row.get("source", "")).upper() == "LEDGER" and row.get("signed_amount", Decimal("0")) > 0:
        return "Potential deposit in transit", "A ledger-side cash increase has no confirmed bank counterpart; it may be a deposit in transit or an unrecorded bank receipt.", "Check subsequent bank statements and deposit evidence, then classify and resolve this item."
    if str(row.get("source", "")).upper() == "LEDGER" and row.get("signed_amount", Decimal("0")) < 0:
        return "Potential outstanding payment", "A ledger-side cash decrease has no confirmed bank counterpart; it may be an outstanding payment or a missing bank debit.", "Check subsequent bank statements and payment evidence, then classify and resolve this item."
    if str(row.get("source", "")).upper() == "BANK" and row.get("signed_amount", Decimal("0")) > 0:
        return "Unidentified deposit", "A bank-side receipt has no confirmed ledger counterpart.", "Trace the payer/reference and check receipts in transit or unapplied cash."
    if str(row.get("source", "")).upper() == "BANK" and row.get("signed_amount", Decimal("0")) < 0:
        return "Unidentified withdrawal", "A bank-side payment has no confirmed ledger counterpart.", "Trace the beneficiary/reference and check outstanding payments or unrecorded charges."
    return "Unmatched transaction", "No approved counterpart was found in the other dataset.", "Inspect amount, date, reference and description; investigate timing differences or missing entries."


def update_exception(exceptions: list[dict], exception_id: str, status: str | None = None, comment: str | None = None) -> list[dict]:
    for item in exceptions:
        if item.get("exception_id") == exception_id:
            if status is not None:
                item["review_status"] = status
            if comment is not None:
                item["reviewer_comment"] = comment
            break
    return exceptions
