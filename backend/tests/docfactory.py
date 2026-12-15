"""Build and store hand-made documents for API tests (no OCR needed)."""

import uuid

from fastapi.testclient import TestClient

from app.main import create_app, workspace_key
from app.recovery import NullVisionProvider
from app.schema import Attempt, DocumentResult, FieldRecord, FieldStatus, Source, Suggestion

SRC = Source(page=1, bbox=[10, 10, 20, 20])
AT = "2026-12-15T09:30:05Z"


def verified(name, value):
    return FieldRecord(
        field=name, original_value=value, final_value=value, status=FieldStatus.VERIFIED,
        verification="confirmed by rule", source=SRC,
    )


def needs_review(name, original=None, suggestion=None, history=()):
    return FieldRecord(
        field=name, original_value=original, final_value=None, status=FieldStatus.NEEDS_REVIEW,
        source=SRC, suggestion=suggestion, recovery_history=list(history),
    )


def recovered(name, original, final):
    return FieldRecord(
        field=name, original_value=original, final_value=final, status=FieldStatus.RECOVERED_VERIFIED,
        verification="re-read and confirmed by rule", source=SRC,
        recovery_history=[
            Attempt(attempt=1, method="ocr", result=original, confidence=0.5),
            Attempt(attempt=2, method="enhance_reocr", result=final, confidence=0.9),
        ],
    )


def suggestion(value, method="arithmetic"):
    return Suggestion(value=value, method=method, validation="not_checked", basis="derived from verified amounts", at=AT)


def make_client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", vision=NullVisionProvider())
    client = TestClient(app)
    client.get("/api/health")  # mints the workspace cookie
    return client, app


def store_doc(client, app, fields, filename="invoice.png", doc_id=None, **extra):
    ws = workspace_key(client.cookies.get("verix_ws"))
    result = DocumentResult(id=doc_id or uuid.uuid4().hex, filename=filename, fields=fields, rule_results=[], **extra)
    app.state.store.save(ws, result, b"png")
    return result.id


def standard_fields():
    """subtotal/tax verified, total needs review (misread), date needs review (unread)."""
    return [
        verified("subtotal", "21,186.00"),
        verified("tax", "3,814.00"),
        needs_review("total", "25,0O0.00", suggestion=suggestion("25,000.00")),
        needs_review("date", None),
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
    """One of every state: verified, recovered, pending (suggestion), human_reviewed-ready, plain needs_review."""
    return [
        verified("subtotal", "21,186.00"),
        verified("tax", "3,814.00"),
        needs_review("total", "25,0O0.00", suggestion=suggestion("25,000.00")),
        recovered("invoice_number", "INV-0O1", "INV-001"),
        needs_review("date", None),
        needs_review("customer_name", "Acme Lt"),
    ]
