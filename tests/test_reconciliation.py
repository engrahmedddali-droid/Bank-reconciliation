from datetime import date, timedelta
from decimal import Decimal
import pandas as pd

from reconciliation import reconcile, reconcile_detailed, validate_match_group


def txn(tid, amount, desc="PAYMENT", day=date(2026, 10, 1), currency="USD", ref=""):
    return {
        "transaction_id": tid,
        "signed_amount": Decimal(str(amount)),
        "transaction_date": day,
        "description": desc,
        "reference_number": ref,
        "currency": currency,
    }


def run(bank, ledger, **kwargs):
    return reconcile_detailed(pd.DataFrame(bank), pd.DataFrame(ledger), **kwargs)


def test_pass1_exact_unique_match_is_auto_approved():
    result = run(
        [txn("b1", "100.00", ref="R-1")],
        [txn("l1", "100.00", ref="R-1")],
    )
    assert len(result["matches"]) == 1
    match = result["matches"][0]
    assert match["match_pass"] == 1
    assert match["match_type"] == "Exact one-to-one"
    assert match["status"] == "Approved"
    assert match["auto_approved"] is True
    assert match["pass_label"] == "Pass 1 — Same amount, same reference, same date"
    assert result["ambiguities"] == []


def test_pass2_same_amount_date_with_different_reference_requires_review():
    result = run(
        [txn("b1", "100", ref="BANK-REF")],
        [txn("l1", "100", ref="ERP-REF")],
    )
    assert len(result["matches"]) == 1
    match = result["matches"][0]
    assert match["match_pass"] == 2
    assert match["status"] == "Pending review"
    assert match["auto_approved"] is False
    assert match["evidence"]["reference_comparison"] == "Different references"


def test_pass2_same_amount_date_with_missing_reference_requires_review():
    result = run(
        [txn("b1", "100", ref="")],
        [txn("l1", "100", ref="ERP-REF")],
    )
    assert len(result["matches"]) == 1
    assert result["matches"][0]["match_pass"] == 2
    assert result["matches"][0]["status"] == "Pending review"


def test_pass3_same_amount_few_days_apart_requires_review():
    result = run(
        [txn("b1", "250", day=date(2026, 10, 1), ref="B-1")],
        [txn("l1", "250", day=date(2026, 10, 3), ref="L-9")],
        date_tolerance_days=3,
    )
    assert len(result["matches"]) == 1
    match = result["matches"][0]
    assert match["match_pass"] == 3
    assert match["status"] == "Pending review"
    assert match["evidence"]["date_difference_days"] == 2


def test_pass3_does_not_match_outside_tolerance():
    result = run(
        [txn("b1", "250", day=date(2026, 10, 1))],
        [txn("l1", "250", day=date(2026, 10, 5))],
        date_tolerance_days=3,
    )
    assert result["matches"] == []


def test_passes_only_consider_transactions_left_from_earlier_passes():
    result = run(
        [
            txn("b-exact", "100", ref="REF-X"),
            txn("b-p2", "200", ref="BANK-P2"),
        ],
        [
            txn("l-exact", "100", ref="REF-X"),
            txn("l-p2", "200", ref="ERP-P2"),
            # An extra same-amount ledger row cannot reuse b-exact after Pass 1.
            txn("l-extra", "100", ref="OTHER"),
        ],
    )
    matches = result["matches"]
    assert [(m["bank_ids"], m["ledger_ids"], m["match_pass"]) for m in matches] == [
        (["b-exact"], ["l-exact"], 1),
        (["b-p2"], ["l-p2"], 2),
    ]
    bank_allocations = [x for m in matches for x in m["bank_ids"]]
    ledger_allocations = [x for m in matches for x in m["ledger_ids"]]
    assert len(bank_allocations) == len(set(bank_allocations))
    assert len(ledger_allocations) == len(set(ledger_allocations))


def test_ambiguous_pass1_candidates_are_blocked_not_sent_to_weaker_passes():
    result = run(
        [txn("b1", "100", ref="DUP-REF")],
        [
            txn("l1", "100", ref="DUP-REF"),
            txn("l2", "100", ref="DUP-REF"),
        ],
    )
    assert result["matches"] == []
    assert len(result["ambiguities"]) == 1
    ambiguity = result["ambiguities"][0]
    assert ambiguity["match_pass"] == 1
    assert ambiguity["bank_ids"] == ["b1"]
    assert set(ambiguity["ledger_ids"]) == {"l1", "l2"}


def test_pass4_one_bank_to_many_ledger_exact_sum():
    result = run(
        [txn("b1", "100", ref="BATCH")],
        [
            txn("l1", "40", ref="A"),
            txn("l2", "60", ref="B"),
        ],
        max_group_size=3,
    )
    assert len(result["matches"]) == 1
    match = result["matches"][0]
    assert match["match_pass"] == 4
    assert match["match_type"] == "One-to-many"
    assert match["status"] == "Pending review"
    assert set(match["ledger_ids"]) == {"l1", "l2"}


def test_pass4_many_bank_to_one_ledger_exact_sum():
    result = run(
        [
            txn("b1", "40", ref="A"),
            txn("b2", "60", ref="B"),
        ],
        [txn("l1", "100", ref="BATCH")],
        max_group_size=3,
    )
    assert len(result["matches"]) == 1
    match = result["matches"][0]
    assert match["match_pass"] == 4
    assert match["match_type"] == "Many-to-one"
    assert match["status"] == "Pending review"
    assert set(match["bank_ids"]) == {"b1", "b2"}


def test_ambiguous_pass4_combinations_are_not_arbitrarily_selected():
    result = run(
        [txn("b1", "100")],
        [
            txn("l1", "40"), txn("l2", "60"),
            txn("l3", "30"), txn("l4", "70"),
        ],
        max_group_size=2,
    )
    assert result["matches"] == []
    assert any(a["match_pass"] == 4 for a in result["ambiguities"])


def test_different_or_unspecified_currencies_never_match():
    result = run(
        [txn("b1", "100", currency="USD", ref="R")],
        [txn("l1", "100", currency="EUR", ref="R")],
    )
    assert result["matches"] == []
    result = run(
        [txn("b1", "100", currency="UNSPECIFIED", ref="R")],
        [txn("l1", "100", currency="UNSPECIFIED", ref="R")],
    )
    assert result["matches"] == []


def test_missing_dates_do_not_enter_date_based_passes():
    result = run(
        [txn("b1", "100", day=None, ref="R")],
        [txn("l1", "100", day=None, ref="R")],
    )
    assert result["matches"] == []


def test_pass_summary_records_counts_by_pass():
    result = run(
        [txn("b1", "100", ref="R1"), txn("b2", "200", ref="B2")],
        [txn("l1", "100", ref="R1"), txn("l2", "200", ref="L2")],
    )
    assert [x["pass_number"] for x in result["pass_summary"]] == [1, 2, 3, 4]
    assert result["pass_summary"][0]["auto_approved"] == 1
    assert result["pass_summary"][1]["pending_finance_review"] == 1


def test_legacy_reconcile_wrapper_returns_match_list():
    matches = reconcile(
        pd.DataFrame([txn("b1", "100", ref="R")]),
        pd.DataFrame([txn("l1", "100", ref="R")]),
    )
    assert isinstance(matches, list)
    assert matches[0]["match_pass"] == 1


def test_manual_group_totals_and_currency_validation():
    good, _ = validate_match_group([txn("b", "100")], [txn("l", "100")])
    bad, _ = validate_match_group([txn("b", "100")], [txn("l", "100", currency="EUR")])
    assert good is True
    assert bad is False


def test_validation_rejects_unknown_currency():
    good, message = validate_match_group(
        [txn("b", "100", currency="UNSPECIFIED")],
        [txn("l", "100", currency="UNSPECIFIED")],
    )
    assert good is False
    assert "Currency is missing" in message
