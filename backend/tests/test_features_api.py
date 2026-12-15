"""C1-C6: events, review, export, samples, health."""

import csv
import io
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.recovery import NullVisionProvider
from make_fixtures import make_invoice

S, T = Decimal("21186"), Decimal("3814")


@pytest.fixture
def app(tmp_path):
    return create_app(data_dir=tmp_path / "data", vision=NullVisionProvider())


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture(scope="module")
def clean_bytes(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "clean.png"
    make_invoice(path, subtotal=S, tax=T)
    return path.read_bytes()


@pytest.fixture(scope="module")
def blurred_bytes(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "blurred.png"
    make_invoice(path, subtotal=S, tax=T, blur_total=True)
    return path.read_bytes()


def upload(client, name, data):
    response = client.post("/api/documents", files={"file": (name, data)})
    assert response.status_code == 201, response.text
    return response.json()


def field(doc, name):
    return next(f for f in doc["fields"] if f["field"] == name)


# --- C1: events ---


def test_upload_result_has_a_server_built_timeline(client, clean_bytes):
    doc = upload(client, "invoice.png", clean_bytes)
    kinds = [e["kind"] for e in doc["events"]]
    assert kinds[0] == "upload" and kinds.count("upload") == 1
    assert kinds.count("ocr") == 7
    assert kinds.count("rule") == 4 + 1  # four rule results plus the closing summary
    assert doc["events"][-1]["message"].startswith("Verification finished:") and doc["events"][-1]["message"].endswith("0 needs review")
    assert all(e["at"].endswith("Z") for e in doc["events"])
    assert "invoice.png" not in json.dumps(doc["events"])
    assert client.get(f"/api/documents/{doc['id']}").json()["events"] == doc["events"]


def test_blurred_upload_timeline_mentions_the_recovery_steps(client, blurred_bytes):
    doc = upload(client, "blurred.png", blurred_bytes)
    assert any(e["kind"] == "recovery" and e["field"] == "total" for e in doc["events"])
