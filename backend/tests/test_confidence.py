import pytest

from app.confidence import (
    ACCEPT_THRESHOLD,
    RETRY_THRESHOLD,
    consensus,
    decide,
    score_field,
)


def test_thresholds_are_the_starting_values():
    assert ACCEPT_THRESHOLD == 0.85
    assert RETRY_THRESHOLD == 0.60


def test_score_high_when_everything_agrees():
    assert score_field(0.95, True, 2, 2) == pytest.approx(0.975)


def test_score_low_when_rules_fail_and_methods_disagree():
    assert score_field(0.41, False, 1, 3) == pytest.approx(0.2717, abs=0.001)


def test_score_treats_unknown_rule_result_as_neutral():
    assert score_field(0.80, None, 1, 1) == pytest.approx(0.5 * 0.80 + 0.3 * 0.5 + 0.2)


def test_decide_buckets():
    assert decide(0.90) == "accept"
    assert decide(0.70) == "retry"
    assert decide(0.30) == "reject"


def test_decide_boundaries():
    assert decide(0.85) == "accept"
    assert decide(0.60) == "retry"


def test_consensus_majority_wins():
    assert consensus(["25,000", "25,000", "2,500"]) == ("25,000", 2)


def test_consensus_ignores_spaces():
    assert consensus(["25 000", "25000", "2,500"]) == ("25000", 2)


def test_consensus_no_winner_when_all_differ():
    assert consensus(["a", "b", "c"]) == (None, 1)


def test_single_reading_is_not_consensus():
    assert consensus(["25,000"]) == (None, 1)


def test_all_none_has_no_consensus():
    assert consensus([None, None]) == (None, 0)


# --- a value the arithmetic confirms is not "low" just because the OCR word score is -------------------------------
from datetime import date as _date  # noqa: E402
from decimal import Decimal  # noqa: E402

from app.heal import field_confidence  # noqa: E402
from app.schema import FieldRecord, FieldStatus  # noqa: E402

_BOOK = {"subtotal": "29,280", "discount": "2,800", "shipping": "500.00", "tax": "5,270.4", "total": "32,250.4"}


def _verified(field: str, value: str) -> FieldRecord:
    return FieldRecord(field=field, original_value=value, final_value=value, status=FieldStatus.VERIFIED, method="ocr")


def test_an_amount_the_totals_equation_confirms_is_at_least_medium_whatever_the_ocr_score():
    for ocr in (0.0, 0.2, 0.4):
        c = field_confidence(_verified("subtotal", "29,280"), ocr, _BOOK, _date(2026, 6, 30))
        assert c.level in ("medium", "high"), (ocr, c.score)


def test_the_ocr_score_still_separates_medium_from_high_when_the_equation_holds():
    low = field_confidence(_verified("total", "32,250.4"), 0.30, _BOOK, _date(2026, 6, 30))
    high = field_confidence(_verified("total", "32,250.4"), 0.95, _BOOK, _date(2026, 6, 30))
    assert low.level == "medium" and high.level == "high" and high.score > low.score


def test_a_failed_equation_still_gives_low_confidence():
    bad = {**_BOOK, "total": "99,999.9"}
    assert field_confidence(_verified("total", "99,999.9"), 0.95, bad, _date(2026, 6, 30)).level != "high"
    assert field_confidence(_verified("total", "99,999.9"), 0.30, bad, _date(2026, 6, 30)).level == "low"


def test_a_date_that_merely_parses_gets_no_such_lift():
    c = field_confidence(_verified("date", "12-May-2021"), 0.10, {"date": "12-May-2021"}, _date(2026, 6, 30))
    assert c.level == "low"  # a valid format does not prove the digits are right
