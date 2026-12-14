"""Write the shared JSON Schema the frontend generates its types from."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.schema import DocumentResult  # noqa: E402

TARGET = Path(__file__).resolve().parents[2] / "shared" / "document-result.schema.json"

if __name__ == "__main__":
    TARGET.write_text(json.dumps(DocumentResult.model_json_schema(), indent=2, sort_keys=True) + "\n")
    print(f"wrote {TARGET}")
