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
    assert decide(0.30) == "review"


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
