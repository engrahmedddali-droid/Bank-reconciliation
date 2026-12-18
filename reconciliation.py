"""Sequential, deterministic bank reconciliation matching passes.

Pass 1: exact signed amount + reference + date + currency (auto-approved only
        when the relationship is unique on both sides).
Pass 2: exact signed amount + same date + same currency, with a different or
        missing reference (finance review).
Pass 3: exact signed amount + same currency + date difference within tolerance
        (finance review).
Pass 4: exact one-to-many or many-to-one total + same currency + date tolerance
        (finance review).

Each pass sees only transactions not allocated or blocked by an earlier pass.
Ambiguous candidates are blocked from weaker passes and returned separately for
finance investigation. Python Decimal arithmetic is used for all amounts.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from itertools import combinations
from typing import Any


def _date_gap(a: date | None, b: date | None) -> int | None:
    if not a or not b:
        return None
    return abs((a - b).days)


def _text(value: Any) -> str:
    return str(value or "").strip().casefold()


def _known_currency(value: Any) -> bool:
    return value not in (None, "", "UNSPECIFIED")


def _same_currency(a: dict, b: dict) -> bool:
    currency = a.get("currency")
    return _known_currency(currency) and currency == b.get("currency")


def _base_match(
    bank_ids: list[str],
    ledger_ids: list[str],
    pass_number: int,
    pass_label: str,
    match_type: str,
    evidence: dict,
    *,
    auto_approved: bool = False,
) -> dict:
    """Create a common match record with an explicit pass tag."""
    bank_part = "-".join(sorted(bank_ids))
    ledger_part = "-".join(sorted(ledger_ids))
    match_id = f"P{pass_number}-B[{bank_part}]-L[{ledger_part}]"
    return {
        "match_id": match_id,
        "bank_ids": list(bank_ids),
        "ledger_ids": list(ledger_ids),
        "match_type": match_type,
        "match_pass": pass_number,
        "pass_number": pass_number,
        "pass_label": pass_label,
        "match_rule": pass_label,
        "approval_method": "Automatic — strict Pass 1" if auto_approved else "Finance review required",
        "auto_approved": auto_approved,
        "review_guidance": {
            1: "Straight-through — unique exact evidence",
            2: "Finance review — reference variation",
            3: "Finance review — date tolerance",
            4: "Finance review — grouped total",
        }.get(pass_number, "Manual investigation"),
        "evidence": evidence,
        "status": "Approved" if auto_approved else "Pending review",
        "reviewer_comment": "",
        "reviewed_at_utc": datetime.now(timezone.utc).isoformat() if auto_approved else "",
        "ai_explanation": "",
    }


def _edge_ambiguities(
    edges: list[tuple[dict, dict, dict]],
    pass_number: int,
    pass_label: str,
) -> tuple[list[tuple[dict, dict, dict]], list[dict], set[str], set[str]]:
    """Return mutually unique pairs; all endpoints of conflicts are blocked.

    A pair is accepted only when its bank row has exactly one candidate and
    its ledger row has exactly one candidate in the current pass. This prevents
    arbitrary selection when duplicate-looking rows exist.
    """
    bank_degree: dict[str, int] = defaultdict(int)
    ledger_degree: dict[str, int] = defaultdict(int)
    for bank, ledger, _ in edges:
        bank_degree[str(bank["transaction_id"])] += 1
        ledger_degree[str(ledger["transaction_id"])] += 1

    accepted = []
    ambiguous_edges = []
    blocked_bank: set[str] = set()
    blocked_ledger: set[str] = set()
    for bank, ledger, evidence in edges:
        bid, lid = str(bank["transaction_id"]), str(ledger["transaction_id"])
        if bank_degree[bid] == 1 and ledger_degree[lid] == 1:
            accepted.append((bank, ledger, evidence))
        else:
            ambiguous_edges.append((bank, ledger, evidence))
            blocked_bank.add(bid)
            blocked_ledger.add(lid)

    diagnostics: list[dict] = []
    if ambiguous_edges:
        pair_rows = []
        bank_ids = sorted(blocked_bank)
        ledger_ids = sorted(blocked_ledger)
        for bank, ledger, evidence in ambiguous_edges:
            pair_rows.append({
                "bank_id": str(bank["transaction_id"]),
                "ledger_id": str(ledger["transaction_id"]),
                "date_difference_days": evidence.get("date_difference_days"),
                "reference_comparison": evidence.get("reference_comparison"),
            })
        diagnostics.append({
            "ambiguity_id": f"AMB-P{pass_number}-" + "-".join(bank_ids + ledger_ids),
            "match_pass": pass_number,
            "pass_number": pass_number,
            "pass_label": pass_label,
            "ambiguity_type": "Multiple possible one-to-one counterparts",
            "bank_ids": bank_ids,
            "ledger_ids": ledger_ids,
            "candidate_pairs": pair_rows,
            "candidate_count": len(pair_rows),
            "explanation": (
                f"Pass {pass_number} found more than one eligible counterpart for at least one "
                "transaction. No pair was selected automatically. These rows were withheld "
                "from later, weaker passes to avoid a false match."
            ),
        })
    return accepted, diagnostics, blocked_bank, blocked_ledger


def _make_pair_evidence(bank: dict, ledger: dict, pass_number: int) -> dict:
    gap = _date_gap(bank.get("transaction_date"), ledger.get("transaction_date"))
    bank_ref = _text(bank.get("reference_number"))
    ledger_ref = _text(ledger.get("reference_number"))
    return {
        "match_pass": pass_number,
        "pass_label": {
            1: "Pass 1 — Same amount, same reference, same date",
            2: "Pass 2 — Same amount and date; reference differs or is missing",
            3: "Pass 3 — Same amount; date within tolerance",
        }[pass_number],
        "amounts_equal": bank.get("signed_amount") == ledger.get("signed_amount"),
        "bank_signed_amount": str(bank.get("signed_amount")),
        "ledger_signed_amount": str(ledger.get("signed_amount")),
        "currency_equal": bank.get("currency") == ledger.get("currency"),
        "bank_currency": bank.get("currency"),
        "ledger_currency": ledger.get("currency"),
        "bank_date": str(bank.get("transaction_date") or ""),
        "ledger_date": str(ledger.get("transaction_date") or ""),
        "date_difference_days": gap,
        "bank_reference": bank.get("reference_number") or "",
        "ledger_reference": ledger.get("reference_number") or "",
        "reference_comparison": "Same reference" if bank_ref and ledger_ref and bank_ref == ledger_ref else (
            "Different references" if bank_ref and ledger_ref else "One or both references missing"
        ),
        "bank_description": bank.get("description") or "",
        "ledger_description": ledger.get("description") or "",
    }


def _eligible_currency_pair(bank: dict, ledger: dict) -> bool:
    return (
        _same_currency(bank, ledger)
        and bank.get("signed_amount") is not None
        and ledger.get("signed_amount") is not None
        and bank.get("signed_amount") == ledger.get("signed_amount")
    )


def reconcile_detailed(
    bank_transactions,
    ledger_transactions,
    date_tolerance_days: int = 3,
    max_group_size: int = 4,
    candidate_limit: int = 18,
) -> dict:
    """Run four sequential matching passes and return matches plus ambiguities.

    Pass 1 is automatically approved only for unique exact matches. Passes 2–4
    are suggestions for finance review. Ambiguous candidates are not forced into
    weaker passes and are returned in ``ambiguities`` for exception reporting.
    """
    if date_tolerance_days < 1:
        raise ValueError("date_tolerance_days must be at least 1 day.")
    if max_group_size < 2:
        raise ValueError("max_group_size must be at least 2 for Pass 4 combinations.")
    if candidate_limit < 2:
        raise ValueError("candidate_limit must be at least 2.")

    bank_rows = bank_transactions.to_dict("records") if hasattr(bank_transactions, "to_dict") else list(bank_transactions)
    ledger_rows = ledger_transactions.to_dict("records") if hasattr(ledger_transactions, "to_dict") else list(ledger_transactions)
    bank_rows = [r for r in bank_rows if r.get("signed_amount") is not None]
    ledger_rows = [r for r in ledger_rows if r.get("signed_amount") is not None]

    suggestions: list[dict] = []
    ambiguities: list[dict] = []
    used_bank: set[str] = set()
    used_ledger: set[str] = set()
    blocked_bank: set[str] = set()
    blocked_ledger: set[str] = set()

    # ---------------- Pass 1: same amount, same reference, same date --------
    pass1_label = "Pass 1 — Same amount, same reference, same date"
    pass1_edges = []
    for bank in bank_rows:
        for ledger in ledger_rows:
            if not _eligible_currency_pair(bank, ledger):
                continue
            gap = _date_gap(bank.get("transaction_date"), ledger.get("transaction_date"))
            bank_ref, ledger_ref = _text(bank.get("reference_number")), _text(ledger.get("reference_number"))
            if gap == 0 and bank_ref and ledger_ref and bank_ref == ledger_ref:
                pass1_edges.append((bank, ledger, _make_pair_evidence(bank, ledger, 1)))
    unique, ambiguous, b_block, l_block = _edge_ambiguities(pass1_edges, 1, pass1_label)
    ambiguities.extend(ambiguous)
    blocked_bank.update(b_block)
    blocked_ledger.update(l_block)
    for bank, ledger, evidence in unique:
        bid, lid = str(bank["transaction_id"]), str(ledger["transaction_id"])
        suggestions.append(_base_match(
            [bid], [lid], 1, pass1_label, "Exact one-to-one", evidence, auto_approved=True,
        ))
        used_bank.add(bid)
        used_ledger.add(lid)

    # ---------------- Pass 2: same amount/date, ref differs or missing ------
    pass2_label = "Pass 2 — Same amount and date; reference differs or is missing"
    pass2_edges = []
    for bank in bank_rows:
        bid = str(bank.get("transaction_id"))
        if bid in used_bank or bid in blocked_bank:
            continue
        for ledger in ledger_rows:
            lid = str(ledger.get("transaction_id"))
            if lid in used_ledger or lid in blocked_ledger:
                continue
            if not _eligible_currency_pair(bank, ledger):
                continue
            if _date_gap(bank.get("transaction_date"), ledger.get("transaction_date")) != 0:
                continue
            bank_ref, ledger_ref = _text(bank.get("reference_number")), _text(ledger.get("reference_number"))
            # A same, non-empty reference belongs to Pass 1, never Pass 2.
            if bank_ref and ledger_ref and bank_ref == ledger_ref:
                continue
            evidence = _make_pair_evidence(bank, ledger, 2)
            pass2_edges.append((bank, ledger, evidence))
    unique, ambiguous, b_block, l_block = _edge_ambiguities(pass2_edges, 2, pass2_label)
    ambiguities.extend(ambiguous)
    blocked_bank.update(b_block)
    blocked_ledger.update(l_block)
    for bank, ledger, evidence in unique:
        bid, lid = str(bank["transaction_id"]), str(ledger["transaction_id"])
        suggestions.append(_base_match([bid], [lid], 2, pass2_label, "Same-day reference variation", evidence))
        used_bank.add(bid)
        used_ledger.add(lid)

    # ---------------- Pass 3: same amount, few days apart ------------------
    pass3_label = "Pass 3 — Same amount; date within tolerance"
    pass3_edges = []
    for bank in bank_rows:
        bid = str(bank.get("transaction_id"))
        if bid in used_bank or bid in blocked_bank:
            continue
        for ledger in ledger_rows:
            lid = str(ledger.get("transaction_id"))
            if lid in used_ledger or lid in blocked_ledger:
                continue
            if not _eligible_currency_pair(bank, ledger):
                continue
            gap = _date_gap(bank.get("transaction_date"), ledger.get("transaction_date"))
            if gap is None or gap < 1 or gap > date_tolerance_days:
                continue
            pass3_edges.append((bank, ledger, _make_pair_evidence(bank, ledger, 3)))
    unique, ambiguous, b_block, l_block = _edge_ambiguities(pass3_edges, 3, pass3_label)
    ambiguities.extend(ambiguous)
    blocked_bank.update(b_block)
    blocked_ledger.update(l_block)
    for bank, ledger, evidence in unique:
        bid, lid = str(bank["transaction_id"]), str(ledger["transaction_id"])
        suggestions.append(_base_match([bid], [lid], 3, pass3_label, "Date-tolerance one-to-one", evidence))
        used_bank.add(bid)
        used_ledger.add(lid)

    # ---------------- Pass 4: one-to-many and many-to-one ------------------
    pass4_label = "Pass 4 — One-to-many / many-to-one exact combination total"
    raw_groups: dict[tuple[tuple[str, ...], tuple[str, ...]], dict] = {}

    def candidate_pool(single: dict, others: list[dict], other_used: set[str], other_blocked: set[str]) -> list[dict]:
        pool = []
        for row in others:
            rid = str(row.get("transaction_id"))
            if rid in other_used or rid in other_blocked:
                continue
            if not _same_currency(single, row) or row.get("signed_amount") is None:
                continue
            gap = _date_gap(row.get("transaction_date"), single.get("transaction_date"))
            if gap is None or gap > date_tolerance_days:
                continue
            # Settlement groups should not be constructed by netting positive
            # receipts against unrelated negative payments.
            if (row["signed_amount"] > 0) != (single["signed_amount"] > 0):
                continue
            pool.append(row)
        pool.sort(key=lambda r: (_date_gap(r.get("transaction_date"), single.get("transaction_date")) or 0,
                                 str(r.get("transaction_id"))))
        return pool[:candidate_limit]

    if max_group_size >= 2:
        # One bank row equals a combination of ledger rows.
        for bank in bank_rows:
            bid = str(bank.get("transaction_id"))
            if bid in used_bank or bid in blocked_bank:
                continue
            pool = candidate_pool(bank, ledger_rows, used_ledger, blocked_ledger)
            for size in range(2, min(max_group_size, len(pool)) + 1):
                for group in combinations(pool, size):
                    total = sum((r["signed_amount"] for r in group), Decimal("0"))
                    if total != bank["signed_amount"]:
                        continue
                    bank_ids = (bid,)
                    ledger_ids = tuple(sorted(str(r["transaction_id"]) for r in group))
                    key = (bank_ids, ledger_ids)
                    gaps = [_date_gap(r.get("transaction_date"), bank.get("transaction_date")) for r in group]
                    raw_groups[key] = {
                        "bank_ids": list(bank_ids), "ledger_ids": list(ledger_ids),
                        "match_type": "One-to-many",
                        "evidence": {
                            "match_pass": 4, "pass_label": pass4_label,
                            "combination_total_agreement": True,
                            "bank_amount": str(bank["signed_amount"]),
                            "ledger_group_total": str(total),
                            "date_differences_days": gaps,
                            "date_tolerance_days": date_tolerance_days,
                            "currency": bank.get("currency"), "currency_equal": True,
                            "combination_size": size,
                        },
                    }

        # Multiple bank rows equal one ledger row.
        for ledger in ledger_rows:
            lid = str(ledger.get("transaction_id"))
            if lid in used_ledger or lid in blocked_ledger:
                continue
            pool = candidate_pool(ledger, bank_rows, used_bank, blocked_bank)
            for size in range(2, min(max_group_size, len(pool)) + 1):
                for group in combinations(pool, size):
                    total = sum((r["signed_amount"] for r in group), Decimal("0"))
                    if total != ledger["signed_amount"]:
                        continue
                    bank_ids = tuple(sorted(str(r["transaction_id"]) for r in group))
                    ledger_ids = (lid,)
                    key = (bank_ids, ledger_ids)
                    gaps = [_date_gap(r.get("transaction_date"), ledger.get("transaction_date")) for r in group]
                    raw_groups[key] = {
                        "bank_ids": list(bank_ids), "ledger_ids": list(ledger_ids),
                        "match_type": "Many-to-one",
                        "evidence": {
                            "match_pass": 4, "pass_label": pass4_label,
                            "combination_total_agreement": True,
                            "bank_group_total": str(total),
                            "ledger_amount": str(ledger["signed_amount"]),
                            "date_differences_days": gaps,
                            "date_tolerance_days": date_tolerance_days,
                            "currency": ledger.get("currency"), "currency_equal": True,
                            "combination_size": size,
                        },
                    }

    # A combination is safe to suggest only when none of its constituent rows
    # appears in another valid combination. Ambiguous groupings go to review as
    # exceptions instead of arbitrarily choosing the first matching sum.
    group_degree: dict[tuple[str, str], int] = defaultdict(int)
    for group in raw_groups.values():
        for bid in group["bank_ids"]:
            group_degree[("BANK", bid)] += 1
        for lid in group["ledger_ids"]:
            group_degree[("ERP", lid)] += 1

    ambiguous_group_members: dict[str, set[str]] = {"BANK": set(), "ERP": set()}
    ambiguous_groups = []
    for group in raw_groups.values():
        members = ([('BANK', x) for x in group["bank_ids"]] + [('ERP', x) for x in group["ledger_ids"]])
        if any(group_degree[m] > 1 for m in members):
            ambiguous_group_members["BANK"].update(group["bank_ids"])
            ambiguous_group_members["ERP"].update(group["ledger_ids"])
            ambiguous_groups.append(group)

    if ambiguous_groups:
        candidate_descriptions = [
            {"bank_ids": g["bank_ids"], "ledger_ids": g["ledger_ids"], "match_type": g["match_type"],
             "bank_or_ledger_total": g["evidence"].get("bank_amount", g["evidence"].get("bank_group_total")),
             "ledger_total": g["evidence"].get("ledger_group_total", g["evidence"].get("ledger_amount"))}
            for g in ambiguous_groups
        ]
        ambiguities.append({
            "ambiguity_id": "AMB-P4-" + str(len(ambiguities) + 1),
            "match_pass": 4, "pass_number": 4, "pass_label": pass4_label,
            "ambiguity_type": "Multiple possible combination groups",
            "bank_ids": sorted(ambiguous_group_members["BANK"]),
            "ledger_ids": sorted(ambiguous_group_members["ERP"]),
            "candidate_groups": candidate_descriptions,
            "candidate_count": len(candidate_descriptions),
            "explanation": (
                "More than one exact-total combination uses at least one of the same transactions. "
                "No combination was selected automatically. Finance review is required."
            ),
        })

    for group in raw_groups.values():
        if any(x in ambiguous_group_members["BANK"] for x in group["bank_ids"]):
            continue
        if any(x in ambiguous_group_members["ERP"] for x in group["ledger_ids"]):
            continue
        suggestions.append(_base_match(
            group["bank_ids"], group["ledger_ids"], 4, pass4_label,
            group["match_type"], group["evidence"], auto_approved=False,
        ))
        used_bank.update(group["bank_ids"])
        used_ledger.update(group["ledger_ids"])

    # Pass totals are reported for the app and exported workpaper.
    pass_summary = []
    for number, label in enumerate([
        "Pass 1 — Same amount, same reference, same date",
        "Pass 2 — Same amount and date; reference differs or is missing",
        "Pass 3 — Same amount; date within tolerance",
        "Pass 4 — One-to-many / many-to-one exact combination total",
    ], start=1):
        pass_matches = [m for m in suggestions if m.get("match_pass") == number]
        pass_ambiguities = [a for a in ambiguities if a.get("match_pass") == number]
        pass_summary.append({
            "pass_number": number,
            "pass_label": label,
            "match_groups": len(pass_matches),
            "auto_approved": sum(1 for m in pass_matches if m.get("auto_approved")),
            "pending_finance_review": sum(1 for m in pass_matches if m.get("status") == "Pending review"),
            "ambiguous_items": len(pass_ambiguities),
        })

    return {
        "matches": suggestions,
        "ambiguities": ambiguities,
        "pass_summary": pass_summary,
        "allocated_bank_ids": sorted(used_bank),
        "allocated_ledger_ids": sorted(used_ledger),
    }


def reconcile(
    bank_transactions,
    ledger_transactions,
    date_tolerance_days: int = 3,
    max_group_size: int = 4,
    candidate_limit: int = 18,
) -> list[dict]:
    """Compatibility wrapper returning match groups only.

    New application code should call :func:`reconcile_detailed` to also retain
    ambiguity diagnostics and matching-pass summaries.
    """
    return reconcile_detailed(
        bank_transactions, ledger_transactions,
        date_tolerance_days=date_tolerance_days,
        max_group_size=max_group_size,
        candidate_limit=candidate_limit,
    )["matches"]


def validate_match_group(bank_rows: list[dict], ledger_rows: list[dict]) -> tuple[bool, str]:
    """Validate a manual group: non-empty sides, equal totals, one known currency."""
    if not bank_rows or not ledger_rows:
        return False, "Select at least one bank transaction and one ledger transaction."
    currencies = {r.get("currency") for r in bank_rows + ledger_rows}
    if len(currencies) != 1:
        return False, "Transactions in different currencies cannot be matched."
    if not currencies or None in currencies or "" in currencies or "UNSPECIFIED" in currencies:
        return False, "Currency is missing. Set an explicit currency before matching."
    if any(r.get("signed_amount") is None for r in bank_rows + ledger_rows):
        return False, "Every selected transaction must have a valid amount."
    bank_total = sum((r["signed_amount"] for r in bank_rows), Decimal("0"))
    ledger_total = sum((r["signed_amount"] for r in ledger_rows), Decimal("0"))
    if bank_total != ledger_total:
        return False, f"Totals do not agree (bank {bank_total}; ledger {ledger_total})."
    return True, f"Totals agree: {bank_total} {next(iter(currencies))}."
