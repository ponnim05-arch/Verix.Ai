"""No route, setting or code path lets a person review, correct or re-run a FIELD: the agent heals on its own.
A person may record a decision about the RESULT of a check (app/review.py). That decision stands beside the automatic
result and changes neither it nor any value."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import limits
from app.main import create_app
from app.recovery import NullVisionProvider
from app.schema import Event

APP_DIR = Path(__file__).resolve().parent.parent / "app"
DOC = "a" * 32


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_review_routes_are_gone(client, method):
    response = client.request(method, f"/api/documents/{DOC}/fields/total/review", json={"decision": "confirmed"})
    assert response.status_code in (404, 405)


@pytest.mark.parametrize("body", [None, {"fields": ["total"]}])
def test_recover_route_is_gone(client, body):
    response = client.post(f"/api/documents/{DOC}/recover", json=body)
    assert response.status_code in (404, 405)


def test_only_the_result_can_be_reviewed(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert not [p for p in paths if "recover" in p]
    assert {p for p in paths if "review" in p} == {"/api/documents/{doc_id}/review", "/api/documents/{doc_id}/review/request"}


def test_event_kind_review_is_gone():
    with pytest.raises(ValueError):
        Event(at="2026-12-15T10:00:00Z", kind="review", message="x")


def test_manual_recovery_settings_are_gone():
    leftovers = [n for n in dir(limits) if any(w in n.lower() for w in ("manual", "recoveries", "recovery_runs"))]
    assert leftovers == []


FORBIDDEN = re.compile(r"human_review|needs_review|reviewed_by|human_reviewed|accepted_suggestion")
# The only lines allowed to name the old contract: the loader that maps rows stored by the human-review
# version onto the current one (file, stripped line). Nothing else may.
ALLOWED = {
    ("db.py", 'LEGACY_COLUMN_RENAMES = (("recovered", "healed"), ("needs_review", "not_recoverable"))'),
    ("db.py", 'LEGACY_REQUEUE_COLUMN = "needs_review"'),
    ("db.py", '_LEGACY_KEYS = ("review", "suggestion", "state", "reviewed_by", "verification")'),
    ("db.py", 'if status == "needs_review":'),
    ("db.py", 'if out.get("outcome") in ("verified", "recovered", "needs_review", "not_processed"):'),
}


def test_nothing_under_backend_app_mentions_the_review_workflow():
    found = {
        (path.name, line.strip())
        for path in APP_DIR.rglob("*.py")
        for line in path.read_text(encoding="utf-8").splitlines()
        if FORBIDDEN.search(line)
    }
    assert found == ALLOWED


def test_the_field_review_modules_are_gone():
    for name in ("suggest", "recovery_run"):
        assert not (APP_DIR / f"{name}.py").exists()
