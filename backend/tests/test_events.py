from datetime import datetime, timedelta, timezone

from app.events import closing_events, iso_utc, read_events
from app.schema import Attempt, DocumentResult, Event, FieldRecord, FieldStatus, RuleResult

NOW = datetime(2026, 12, 15, 9, 30, 5, 123456, tzinfo=timezone.utc)
AT = "2026-12-15T09:30:05Z"


def verified(field, value):
    return FieldRecord(
        field=field, original_value=value, final_value=value,
        status=FieldStatus.VERIFIED, method="ocr", checks_passed=["a rule passed"],
    )


def unresolved(field, original=None, history=()):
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


def test_one_ocr_event_per_field_with_just_the_value_and_no_filename():
    fields = [verified("total", "25,000"), unresolved("date", None)]
    events = read_events(doc(fields), NOW)
    assert [(e.kind, e.field, e.message) for e in events] == [
        ("ocr", "total", "Read total: 25,000"),
        ("ocr", "date", "Could not read date"),
    ]
    assert all(e.at == AT and "secret-name" not in e.message for e in events)


def test_a_very_long_value_is_cut_short():
    long = "9" * 400
    event = read_events(doc([unresolved("total", long)]), NOW)[0]
    assert len(event.message) < 160 and event.message.endswith("...")


def test_one_rule_event_per_rule_result():
    rules = [
        RuleResult(name="totals", passed=True, detail="1 + 2 = 3", fields=["subtotal", "tax", "total"]),
        RuleResult(name="gstin", passed=False, detail="bad checksum", fields=["gstin"]),
        RuleResult(name="gst_rate", passed=True, detail="18% slab", fields=["subtotal", "tax"]),
        RuleResult(name="date", passed=True, detail="valid", fields=["date"]),
    ]
    events = closing_events(doc([verified("total", "3")], rules), NOW)[:-1]
    assert all(e.kind == "rule" for e in events)
    assert [e.message for e in events] == [
        "Totals check passed: 1 + 2 = 3",
        "GSTIN check failed: bad checksum",
        "GST rate check passed: 18% slab",
        "Date check passed: valid",
    ]


def test_the_closing_lines_never_restate_attempts():
    # every attempt was already streamed live by the healer with its real outcome (skipped, calculated, ...):
    # the closing lines must not re-describe it as a reading
    history = [
        Attempt(attempt=1, method="derive", result="25,000", confidence=None),
        Attempt(attempt=2, method="vision_model", result=None, confidence=None),
    ]
    events = closing_events(doc([unresolved("total", None, history)]), NOW)
    assert [e.kind for e in events] == ["rule"]


def test_final_event_summarises_counts_and_comes_last():
    fields = [verified("date", "x"), recovered("total", "2?,000", "25,000"), unresolved("tax")]
    events = closing_events(doc(fields), NOW)
    assert events[-1].field is None and events[-1].kind == "rule"
    assert events[-1].message == "Verification finished: 1 verified, 1 auto-healed, 0 filled, 1 not recoverable"


def test_is_deterministic_and_pure():
    d = doc([verified("total", "25,000"), unresolved("tax")])
    before = d.model_dump()
    assert closing_events(d, NOW) == closing_events(d, NOW) and read_events(d, NOW) == read_events(d, NOW)
    assert d.model_dump() == before


def test_events_never_carry_a_reason_or_filename():
    d = doc([unresolved("total", "1")])
    assert all("note" not in e.message.lower() for e in read_events(d, NOW) + closing_events(d, NOW))


def test_append_event_keeps_the_timeline_bounded_by_dropping_the_oldest_export_line():
    from app.events import MAX_EVENTS, append_event

    d = doc([unresolved("total", "1")])
    d.events = [Event(at=AT, kind="upload", message="Document uploaded and queued for reading"), *read_events(d, NOW)]
    for i in range(MAX_EVENTS + 20):
        append_event(d, Event(at=AT, kind="export", message=f"Exported {i}"))
    assert len(d.events) == MAX_EVENTS
    assert d.events[0].kind == "upload"  # the original history is never dropped
    assert d.events[-1].message.endswith(str(MAX_EVENTS + 19))
