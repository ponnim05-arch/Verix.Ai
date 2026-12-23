"""Texts to vectors that are close when the texts mean the same, computed on this server (no text leaves it).

The model is all-MiniLM-L6-v2 (Apache-2.0), 8-bit, 22 MB; `scripts/fetch_model.py` downloads the pinned files and the
Docker image has them. Without them `embed` returns None and every caller falls back to matching words.
"""

import logging
import os
import re
import threading
import unicodedata
from functools import lru_cache
from pathlib import Path

import numpy as np

log = logging.getLogger("verix.embed")
DEFAULT_DIR = Path(__file__).resolve().parents[1] / "models" / "minilm"
MAX_TOKENS = 256  # what the model was trained on; a longer text is cut
BATCH = 16
_PUNCTUATION = re.compile(r"[!-/:-@\[-`{-~]")


def _words(text: str) -> list[str]:
    """Split at spaces, and each punctuation mark on its own (currency signs and other scripts stay in their word)."""
    spaced = "".join(f" {c} " if _PUNCTUATION.match(c) or unicodedata.category(c).startswith("P") else c for c in text)
    return spaced.split()


_lock = threading.Lock()


class _Model:
    def __init__(self, folder: Path):
        import onnxruntime  # here, so an installation without the model never pays for it

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1  # a small host has a tenth of a core
        options.enable_cpu_mem_arena = False  # give the memory back: OCR needs it on a 512 MB host
        self.session = onnxruntime.InferenceSession(str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"])
        self.vocab = {t: i for i, t in enumerate((folder / "vocab.txt").read_text(encoding="utf-8").splitlines())}

    def tokens(self, text: str) -> list[int]:
        """BERT's lower-case WordPiece: each word is cut into the longest pieces the vocabulary has."""
        plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
        out: list[int] = []
        for word in _words(plain):
            pieces, start = [], 0
            while start < len(word):
                end = next((e for e in range(len(word), start, -1) if ("##" if start else "") + word[start:e] in self.vocab), None)
                if end is None:
                    pieces = [self.vocab["[UNK]"]]
                    break
                pieces.append(self.vocab[("##" if start else "") + word[start:end]])
                start = end
            out += pieces
        return [self.vocab["[CLS]"], *out[: MAX_TOKENS - 2], self.vocab["[SEP]"]]

    def run(self, texts: list[str]) -> np.ndarray:
        rows = [self.tokens(t) for t in texts]
        width = max(map(len, rows))
        ids = np.array([r + [0] * (width - len(r)) for r in rows], dtype=np.int64)
        mask = np.array([[1] * len(r) + [0] * (width - len(r)) for r in rows], dtype=np.int64)
        hidden = self.session.run(None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)})[0]
        mean = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
        return (mean / np.linalg.norm(mean, axis=1, keepdims=True)).astype(np.float32)


@lru_cache(maxsize=1)
def _model() -> _Model | None:
    folder = Path(os.environ.get("VERIX_EMBED_DIR") or DEFAULT_DIR)
    try:
        return _Model(folder)
    except Exception as exc:  # no files, or a processor the runtime does not support: words are matched instead
        log.warning("meaning search is off (%s): matching words instead", type(exc).__name__)
        return None


_known: dict[str, np.ndarray] = {}  # product names come back on every page load: at most 5000 are kept


def embed_names(texts: list[str]) -> np.ndarray | None:
    """`embed` for short names that are asked for again and again."""
    missing = [t for t in dict.fromkeys(texts) if t not in _known]
    if missing:
        fresh = embed(missing)
        if fresh is None:
            return None
        if len(_known) > 5000:
            _known.clear()
            return embed(texts)
        _known.update(zip(missing, fresh))
    return np.stack([_known[t] for t in texts]) if texts else embed([])


def available() -> bool:
    with _lock:
        return _model() is not None


def embed(texts: list[str]) -> np.ndarray | None:
    """One unit vector per text (rows of 384), or None when the model is not installed."""
    with _lock:
        model = _model()
        if model is None:
            return None
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        return np.concatenate([model.run(texts[i : i + BATCH]) for i in range(0, len(texts), BATCH)])
