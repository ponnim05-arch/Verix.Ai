"""Download the pinned files of the small search model (see app/embed.py) and check them.

    python scripts/fetch_model.py [FOLDER]      default: backend/models/minilm
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

BASE = "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
FILES = {
    "model.onnx": ("onnx/model_quint8_avx2.onnx", "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
    "vocab.txt": ("vocab.txt", "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3"),
}


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, (path, digest) in FILES.items():
        target = folder / name
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            continue
        data = urllib.request.urlopen(f"{BASE}/{path}", timeout=120).read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"{name}: the download is not the expected file")
        target.write_bytes(data)
    print(f"search model ready in {folder}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "models" / "minilm")
