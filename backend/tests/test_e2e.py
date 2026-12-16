"""Phase 1 acceptance: upload through the HTTP API and read the stored result back."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from docfactory import follow
from make_fixtures import make_invoice

S, T = Decimal("21186.44"), Decimal("3813.56")


class StandInVision:
    """Returns the true total, like a good vision model; counts calls."""

    def __init__(self):
        self.calls = 0

    def read_region(self, image, field):
        self.calls += 1
        return "25,000.00"


def post(client, path):
    return follow(client, client.post("/api/documents", files={"file": (path.name, path.read_bytes())}))


def field(body, name):
    return next(f for f in body["fields"] if f["field"] == name)


@pytest.fixture
def fixtures(tmp_path):
    paths = {
        "clean": tmp_path / "clean.png",
        "blurred": tmp_path / "blurred.png",
        "misread": tmp_path / "misread.png",
    }
    make_invoice(paths["clean"], subtotal=S, tax=T)
    make_invoice(paths["blurred"], subtotal=S, tax=T, blur_total=True)
    make_invoice(paths["misread"], subtotal=S, tax=T, total_text="Rs. 2,500.00")
    return paths


@pytest.fixture
def no_key_client(tmp_path, monkeypatch):
    for var in ("VERIX_VISION_PROVIDER", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    return TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data"))


@pytest.fixture
def vision_client(tmp_path):
    vision = StandInVision()
    return TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=vision)), vision


def test_e2e_clean_invoice_has_nothing_not_recoverable(vision_client, fixtures):
    client, vision = vision_client
    body = post(client, fixtures["clean"]).json()
    assert [f["field"] for f in body["fields"] if f["status"] == "not_recoverable"] == []
    assert vision.calls == 0


def test_e2e_blurred_total_is_recovered_with_vision(vision_client, fixtures):
    client, _ = vision_client
    body = post(client, fixtures["blurred"]).json()
    total = field(body, "total")
    assert total["status"] == "healed"
    assert total["final_value"] == "25,000.00"
    assert total["recovery_history"][-1]["method"] == "vision_model"


def test_e2e_blurred_total_without_a_key_is_calculated_never_read(no_key_client, fixtures):
    body = post(no_key_client, fixtures["blurred"]).json()
    total = field(body, "total")
    assert total["status"] == "derived" and total["final_value"] == "25,000.00"
    assert total["original_value"] != "25,000.00" and total["evidence"]["kind"] == "formula"
    assert field(body, "subtotal")["status"] == "verified"  # the printed 18% confirms subtotal and tax
    assert field(body, "subtotal")["original_value"] == "Rs. 21,186.44"


def test_e2e_misread_total_is_corrected_and_the_original_is_kept(vision_client, fixtures):
    client, _ = vision_client
    created = post(client, fixtures["misread"]).json()
    total = field(created, "total")
    assert total["original_value"] == "Rs. 2,500.00"
    assert total["final_value"] == "25,000.00"
    assert total["status"] == "healed"
    stored = client.get(f"/api/documents/{created['id']}").json()
    assert stored == created
    assert client.get(f"/api/documents/{created['id']}/image").status_code == 200
