import json
from pathlib import Path

from app.schema import DocumentResult

SHARED = Path(__file__).resolve().parents[2] / "shared" / "document-result.schema.json"


def test_committed_schema_is_up_to_date():
    assert SHARED.exists(), "run: python backend/scripts/export_schema.py"
    assert json.loads(SHARED.read_text()) == DocumentResult.model_json_schema()
