"""Suggestions: unambiguous format fixes and arithmetic from verified amounts. Never a final value."""

from datetime import date

from app.rules import check_date, check_gstin
from app.schema import FieldRecord, FieldStatus
from app.suggest import make_suggestion, suggest_date, suggest_gstin

TODAY = date(2026, 6, 1)
AT = "2026-06-01T10:00:00Z"
VALID = "27AAPFU0939F1ZV"


def rec(field, original, status=FieldStatus.NEEDS_REVIEW, final=None):
    if status == FieldStatus.NEEDS_REVIEW:
        return FieldRecord(field=field, original_value=original, final_value=None, status=status)
    return FieldRecord(field=field, original_value=original, final_value=final or original, status=status, verification="rule passed")


def test_one_o_for_zero_in_a_gstin_is_fixed():
    fix = suggest_gstin("27AAPFUO939F1ZV")
    assert fix is not None and fix[0] == VALID
    assert check_gstin(fix[0]).passed
    assert "O" in fix[1] and "0" in fix[1]


def test_one_i_for_one_and_one_s_for_five_and_b_for_eight_are_fixed():
    from app.rules import gstin_check_char

    for good, bad in (("1", "I"), ("5", "S"), ("8", "B")):
        digits = f"27AAPFU{good}939F1Z"
        gstin = digits + gstin_check_char(digits)
        assert check_gstin(gstin).passed
        broken = gstin[:7] + bad + gstin[8:]
        fix = suggest_gstin(broken)
        assert fix is not None and fix[0] == gstin, (good, bad)


def test_two_confusions_at_once_give_no_suggestion():
    assert suggest_gstin("27AAPFUO93OF1ZV") is None


def test_ambiguous_fixes_give_no_suggestion():
    # Found by search: swapping the entity character OR the check character each makes a valid GSTIN.
    s = "27AAPFU0001F1Z1"
    assert not check_gstin(s).passed
    assert check_gstin("27AAPFU0001F1ZI").passed and check_gstin("27AAPFU0001FIZ1").passed
    assert suggest_gstin(s) is None


def test_a_valid_gstin_gets_no_suggestion():
    assert suggest_gstin(VALID) is None


def test_a_fix_that_still_fails_the_checksum_is_not_offered():
    assert suggest_gstin("27AAPFUO939F1ZW") is None  # O -> 0 fixes the layout but the check character is still wrong


def test_date_with_dot_separators_and_a_day_over_twelve_is_normalised():
    fix = suggest_date("14.03.2025", TODAY)
    assert fix is not None and fix[0] == "14/03/2025"
    assert check_date(fix[0], TODAY).passed


def test_an_ambiguous_day_month_order_gives_no_date_suggestion():
    assert suggest_date("03.04.2025", TODAY) is None


def test_a_symmetric_day_month_is_a_single_reading():
    fix = suggest_date("05.05.2025", TODAY)
    assert fix is not None and fix[0] == "05/05/2025"


def test_confusable_letters_in_a_date_are_fixed_when_the_result_is_a_real_date():
    fix = suggest_date("14/O3/2025", TODAY)
    assert fix is not None and fix[0] == "14/03/2025"


def test_a_future_or_impossible_date_gets_no_suggestion():
    assert suggest_date("14.03.2031", TODAY) is None
    assert suggest_date("31.02.2025", TODAY) is None


def test_make_suggestion_for_gstin_is_not_checked_as_final_and_has_a_basis():
    records = {"gstin": rec("gstin", "27AAPFUO939F1ZV")}
    s = make_suggestion(records["gstin"], records, TODAY, AT)
    assert s is not None
    assert s.value == VALID and s.method == "format_correction" and s.validation == "passed"
    assert s.basis and s.at == AT


def test_make_suggestion_never_touches_the_record():
    records = {"gstin": rec("gstin", "27AAPFUO939F1ZV")}
    make_suggestion(records["gstin"], records, TODAY, AT)
    assert records["gstin"].final_value is None and records["gstin"].status == FieldStatus.NEEDS_REVIEW


def test_arithmetic_suggestion_from_two_verified_amounts():
    records = {
        "subtotal": rec("subtotal", "Rs. 21,186.00", FieldStatus.VERIFIED),
        "tax": rec("tax", "Rs. 3,814.00", FieldStatus.VERIFIED),
        "total": rec("total", None),
    }
    s = make_suggestion(records["total"], records, TODAY, AT)
    assert s is not None and s.method == "arithmetic"
    assert s.value == "Rs. 25,000.00"
    assert s.validation == "not_checked"  # derived by the very rule that would check it
    assert "subtotal" in s.basis and "tax" in s.basis


def test_arithmetic_suggestion_for_an_unreadable_subtotal():
    records = {
        "subtotal": rec("subtotal", "Rs. 21,l86.00"),
        "tax": rec("tax", "Rs. 3,814.00", FieldStatus.VERIFIED),
        "total": rec("total", "Rs. 25,000.00", FieldStatus.VERIFIED),
    }
    s = make_suggestion(records["subtotal"], records, TODAY, AT)
    assert s is not None and s.value == "Rs. 21,186.00"


def test_no_arithmetic_suggestion_when_the_other_amounts_are_not_verified():
    records = {
        "subtotal": rec("subtotal", "Rs. 21,186.00"),  # read but NOT verified
        "tax": rec("tax", "Rs. 3,814.00", FieldStatus.VERIFIED),
        "total": rec("total", None),
    }
    assert make_suggestion(records["total"], records, TODAY, AT) is None


def test_no_arithmetic_suggestion_when_the_amount_was_read_fine():
    records = {
        "subtotal": rec("subtotal", "Rs. 21,186.00", FieldStatus.VERIFIED),
        "tax": rec("tax", "Rs. 3,814.00", FieldStatus.VERIFIED),
        "total": rec("total", "Rs. 26,000.00"),
    }
    assert make_suggestion(records["total"], records, TODAY, AT) is None


def test_a_negative_derived_amount_is_not_suggested():
    records = {
        "subtotal": rec("subtotal", None),
        "tax": rec("tax", "Rs. 3,814.00", FieldStatus.VERIFIED),
        "total": rec("total", "Rs. 100.00", FieldStatus.VERIFIED),
    }
    assert make_suggestion(records["subtotal"], records, TODAY, AT) is None


def test_no_suggestion_for_a_verified_field():
    records = {"gstin": rec("gstin", VALID, FieldStatus.VERIFIED)}
    assert make_suggestion(records["gstin"], records, TODAY, AT) is None
