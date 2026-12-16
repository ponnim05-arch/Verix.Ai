"""Build and store hand-made documents for API tests (no OCR needed)."""

import uuid

from fastapi.testclient import TestClient

from app.main import create_app, workspace_key
from app.recovery import NullVisionProvider
from app.schema import Attempt, DocumentResult, Evidence, FieldRecord, FieldStatus, Source

SRC = Source(page=1, bbox=[10, 10, 20, 20])
AT = "2026-12-15T09:30:05Z"


def verified(name, value):
    return FieldRecord(
        field=name, original_value=value, final_value=value, status=FieldStatus.VERIFIED,
        method="ocr", checks_passed=["confirmed by rule"], source=SRC,
    )


def not_recoverable(name, original=None, history=(), reason="Awaiting healing"):
    return FieldRecord(
        field=name, original_value=original, final_value=None, status=FieldStatus.NOT_RECOVERABLE,
        reason=reason, source=SRC, recovery_history=list(history),
    )


def healed(name, original, final):
    return FieldRecord(
        field=name, original_value=original, final_value=final, status=FieldStatus.HEALED,
        method="enhance_reocr", checks_passed=["re-read and confirmed by rule"], source=SRC,
        recovery_history=[
            Attempt(attempt=1, method="ocr", result=original, confidence=0.5),
            Attempt(attempt=2, method="enhance_reocr", result=final, confidence=0.9),
        ],
    )


def derived(name, final, formula="subtotal + tax", inputs=None):
    return FieldRecord(
        field=name, original_value=None, final_value=final, status=FieldStatus.DERIVED, method="derive",
        evidence=Evidence(kind="formula", formula=formula, inputs=inputs or {"subtotal": "21,186.00", "tax": "3,814.00"}),
    )


def from_history(name, final, sources=("b" * 32,)):
    return FieldRecord(
        field=name, original_value=None, final_value=final, status=FieldStatus.FROM_HISTORY, method="history",
        evidence=Evidence(kind="history", source_documents=list(sources)),
    )


def follow(client, response):
    """An upload answers 202 with only an id. With inline jobs the job is already finished, so GET the result.
    Any other answer (a 4xx/5xx) is returned unchanged."""
    if response.status_code != 202:
        return response
    body = response.json()
    assert set(body) == {"id", "processing"} and body["processing"] == "queued", body
    return client.get(f"/api/documents/{body['id']}")


def make_client(tmp_path):
    app = create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider())
    client = TestClient(app)
    client.get("/api/health")  # mints the workspace cookie
    return client, app


def store_doc(client, app, fields, filename="invoice.png", doc_id=None, **extra):
    ws = workspace_key(client.cookies.get("verix_ws"))
    result = DocumentResult(id=doc_id or uuid.uuid4().hex, filename=filename, fields=fields, rule_results=[], **extra)
    app.state.store.save(ws, result, b"png")
    return result.id


def standard_fields():
    """subtotal/tax verified, total not recoverable (misread), date not recoverable (unread)."""
    return [
        verified("subtotal", "21,186.00"),
        verified("tax", "3,814.00"),
        not_recoverable("total", "25,0O0.00"),
        not_recoverable("date", None),
    ]


def field(doc, name):
    return next(f for f in doc["fields"] if f["field"] == name)


def recovery_event(field_name, n=1, run=1, outcome="unsuccessful", recovered_value=None, method="enhance_reocr"):
    from app.schema import RecoveryEvent

    return RecoveryEvent(
        id=f"r{run}-{field_name}-{n}", run=run, at=AT, field=field_name, attempt=n, original_value="25,0O0.00",
        detected_error="total does not match", error_category="ocr_misread", diagnosis="A digit looks misread.",
        method=method, recovered_value=recovered_value, confidence_before=0.4, confidence_after=0.6,
        validation_result="failed" if recovered_value is None else "passed", outcome=outcome,
    )


def rich_fields():
    """One of every status: verified, healed, derived, from_history and not_recoverable."""
    return [
        verified("subtotal", "21,186.00"),
        verified("tax", "3,814.00"),
        derived("total", "25,000.00"),
        healed("invoice_number", "INV-0O1", "INV-001"),
        from_history("vendor_name", "Acme Traders Pvt Ltd"),
        not_recoverable("date", None),
        not_recoverable("customer_name", "Acme Lt"),
    ]
