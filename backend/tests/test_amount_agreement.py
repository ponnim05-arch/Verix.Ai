"""An amount whose totals arithmetic CANNOT run (a needed amount was never read) may heal when two INDEPENDENT engines
(OCR and the vision model) read the same number; never when the arithmetic can run and fails, when the readings
differ, or when only Tesseract (one engine, however many re-reads) says so."""

from tests.test_text_gate import BLANK, LIMITS, TODAY, Vision, _heal, _open  # noqa: F401


def test_total_heals_when_ocr_and_vision_agree_and_the_arithmetic_cannot_run(monkeypatch):
    record = _heal(
        _open("total", "32,250.4", 0.43), monkeypatch,
        reads={"enhance_reocr": ("€ 32,250.4", 0.4), "alt_ocr": ("z 32,250.4", 0.3)},
        vision=Vision(total="₹ 32,250.4"),
    )
    assert record.status.value == "healed" and record.final_value is not None
    assert "32,250.4" in record.final_value


def test_one_engine_however_many_rereads_never_heals_it(monkeypatch):
    record = _heal(
        _open("total", "32,250.4", 0.43), monkeypatch,
        reads={"enhance_reocr": ("€ 32,250.4", 0.9), "alt_ocr": ("32,250.4", 0.9), "preprocess_contrast": ("32,250.4", 0.9)},
        vision=None,
    )
    assert record.status.value == "not_recoverable" and record.final_value is None


def test_a_vision_reading_that_differs_from_ocr_never_heals_it(monkeypatch):
    record = _heal(
        _open("total", "32,250.4", 0.43), monkeypatch,
        reads={"enhance_reocr": ("32,250.4", 0.9)},
        vision=Vision(total="₹ 32,280.4"),
    )
    assert record.status.value == "not_recoverable" and record.final_value is None


def test_a_lone_vision_reading_never_heals_it(monkeypatch):
    record = _heal(_open("total", None, None), monkeypatch, reads={}, vision=Vision(total="₹ 32,250.4"))
    assert record.status.value == "not_recoverable" and record.final_value is None


def test_when_the_arithmetic_can_run_and_fails_two_engines_reading_the_misprint_do_not_heal_it(monkeypatch):
    # subtotal and tax are confirmed; the page PRINTS a wrong total, which OCR and the vision model both read faithfully
    from app import heal as heal_module
    from app.derived import ensure_derived
    from app.heal import heal_document
    from app.schema import DocumentResult, FieldRecord, FieldStatus

    def done(field, value):
        return FieldRecord(field=field, original_value=value, final_value=value, status=FieldStatus.VERIFIED, method="ocr")

    monkeypatch.setattr(heal_module, "read_step", lambda method, image, field, bbox, provider:
                        (None, None) if method == "vision_model" else ("99,999.9", 0.9))
    result = ensure_derived(DocumentResult(
        id="b" * 32, filename="x.png",
        fields=[done("subtotal", "29,280"), done("tax", "5,270.4"), _open("total", "99,999.9", 0.5)],
        rule_results=[], validated_on=TODAY.isoformat(),
    ), TODAY)
    healed = heal_document(result, BLANK, vision=Vision(total="99,999.9"), limits=LIMITS, today=TODAY)
    total = next(f for f in healed.fields if f.field == "total")
    assert total.status.value == "not_recoverable" and total.final_value is None
