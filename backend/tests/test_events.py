from datetime import datetime, timedelta, timezone

from app.events import build_events, iso_utc
from app.schema import Attempt, DocumentResult, FieldRecord, FieldStatus, RuleResult

NOW = datetime(2026, 12, 15, 9, 30, 5, 123456, tzinfo=timezone.utc)
AT = "2026-12-15T09:30:05Z"


def verified(field, value):
    return FieldRecord(
        field=field, original_value=value, final_value=value,
        status=FieldStatus.VERIFIED, method="ocr", checks_passed=["a rule passed"],
    )


def needs_review(field, original=None, history=()):
    return FieldRecord(
        field=field, original_value=original, final_value=None,
        status=FieldStatus.NOT_RECOVERABLE, reason="Awaiting healing", recovery_history=list(history),
    )


def recovered(field, original, final):
    history = [
        Attempt(attempt=1, method="ocr", result=original, confidence=0.4),
        Attempt(attempt=2, method="enhance_reocr", result=final, confidence=0.9),
    ]
    return FieldRecord(
        field=field, original_value=original, final_value=final,
        status=FieldStatus.HEALED, method="enhance_reocr", checks_passed=["totals match"],
        recovery_history=history,
    )


def doc(fields, rules=()):
    return DocumentResult(id="a" * 32, filename="secret-name.png", fields=fields, rule_results=list(rules))


def test_iso_utc_is_z_suffixed_whole_seconds_and_converts_zones():
    assert iso_utc(NOW) == AT
    ist = datetime(2026, 12, 15, 15, 0, 5, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert iso_utc(ist) == "2026-12-15T09:30:05Z"
    assert iso_utc(datetime(2026, 12, 15, 9, 30, 5)) == AT  # naive is taken as UTC


def test_first_event_is_one_upload_event_without_the_filename():
    events = build_events(doc([verified("total", "25,000")]), NOW)
    uploads = [e for e in events if e.kind == "upload"]
    assert len(uploads) == 1 and events[0] is uploads[0]
    assert "secret-name" not in uploads[0].message
    assert all(e.at == AT for e in events)


def test_one_ocr_event_per_field_with_just_the_value():
    fields = [verified("total", "25,000"), needs_review("date", None)]
    events = [e for e in build_events(doc(fields), NOW) if e.kind == "ocr"]
    assert [(e.field, e.message) for e in events] == [
        ("total", "Read total: 25,000"),
        ("date", "Could not read date"),
    ]


def test_a_very_long_value_is_cut_short():
    long = "9" * 400
    event = next(e for e in build_events(doc([needs_review("total", long)]), NOW) if e.kind == "ocr")
    assert len(event.message) < 160 and event.message.endswith("...")


def test_one_rule_event_per_rule_result():
    rules = [
        RuleResult(name="totals", passed=True, detail="1 + 2 = 3", fields=["subtotal", "tax", "total"]),
        RuleResult(name="gstin", passed=False, detail="bad checksum", fields=["gstin"]),
        RuleResult(name="gst_rate", passed=True, detail="18% slab", fields=["subtotal", "tax"]),
        RuleResult(name="date", passed=True, detail="valid", fields=["date"]),
    ]
    events = [e for e in build_events(doc([verified("total", "3")], rules), NOW) if e.kind == "rule"][:-1]
    assert [e.message for e in events] == [
        "Totals check passed: 1 + 2 = 3",
        "GSTIN check failed: bad checksum",
        "GST rate check passed: 18% slab",
        "Date check passed: valid",
    ]


def test_recovery_attempts_after_the_first_become_recovery_and_vision_events():
    history = [
        Attempt(attempt=1, method="ocr", result="2?,000", confidence=0.3),
        Attempt(attempt=2, method="enhance_reocr", result=None, confidence=None),
        Attempt(attempt=3, method="alt_ocr", result="25,000", confidence=0.5),
        Attempt(attempt=4, method="vision_model", result="25,000", confidence=None),
    ]
    events = build_events(doc([needs_review("total", "2?,000", history)]), NOW)
    steps = [e for e in events if e.kind in ("recovery", "vision")]
    assert [(e.kind, e.field) for e in steps] == [("recovery", "total"), ("recovery", "total"), ("vision", "total")]
    assert steps[0].message == "Enhanced re-read of total: no reading"
    assert steps[1].message == "Alternative OCR of total: read 25,000"
    assert steps[2].message == "Vision model read of total: read 25,000"


def test_no_events_for_a_single_first_attempt():
    history = [Attempt(attempt=1, method="ocr", result="1", confidence=0.9)]
    events = build_events(doc([needs_review("total", "1", history)]), NOW)
    assert not [e for e in events if e.kind in ("recovery", "vision")]


def test_final_event_summarises_counts_and_comes_last():
    fields = [verified("date", "x"), recovered("total", "2?,000", "25,000"), needs_review("tax")]
    events = build_events(doc(fields), NOW)
    assert events[-1].field is None and events[-1].kind == "rule"
    assert events[-1].message == "Verification finished: 1 verified, 1 auto-healed, 0 filled, 1 not recoverable"


def test_is_deterministic_and_pure():
    d = doc([verified("total", "25,000"), needs_review("tax")])
    before = d.model_dump()
    assert build_events(d, NOW) == build_events(d, NOW)
    assert d.model_dump() == before


def test_events_never_carry_a_reason_or_filename():
    d = doc([needs_review("total", "1")])
    assert all("note" not in e.message.lower() for e in build_events(d, NOW))


def test_append_event_keeps_the_timeline_bounded_by_dropping_the_oldest_review_or_export():
    from app.events import MAX_EVENTS, append_event
    from app.schema import Event

    d = doc([needs_review("total", "1")])
    d.events = build_events(d, NOW)
    for i in range(MAX_EVENTS + 20):
        append_event(d, Event(at=AT, kind="review", field="total", message=f"Review corrected for total {i}"))
    assert len(d.events) == MAX_EVENTS
    assert d.events[0].kind == "upload"  # the original history is never dropped
    assert d.events[-1].message.endswith(str(MAX_EVENTS + 19))
