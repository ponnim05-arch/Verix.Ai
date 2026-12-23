"""Find invoices by what they are about ("office furniture"), not only by exact words.

A vector per document is kept encrypted (record kind "vector") and compared here, because a database cannot search what it
cannot read. It is made on the first search after an invoice arrives and renewed when the invoice's text changes.
"""

import base64
import hashlib

import numpy as np

from app.business import Entry
from app.db import Store
from app.embed import embed
from app.products import _share_a_word, _words

NEAR = 0.36  # cosine of a question and an invoice that is about it (tests/test_search.py)
MAX_NEW = 300  # vectors made in one request; the rest follow with the next search
LIMIT = 20


def text_of(entry: Entry) -> str:
    party = entry.buyer if entry.section == "sale" else entry.seller
    return " ".join([", ".join(dict.fromkeys(i[0] for i in entry.items)), party or "", entry.number or ""]).strip()


def find(store: Store, workspace: str, entries: list[Entry], question: str) -> dict:
    """{"ids": best first, "by_meaning": bool, "pending": invoices not looked at yet}."""
    entries = [e for e in entries if e.processing == "done" and text_of(e)]
    asked = _words(question)
    query = embed([question])
    vectors: dict[str, np.ndarray] = {}
    pending = 0
    if query is not None:
        stored = dict(store.records(workspace, "vector"))
        marks = {e.id: hashlib.sha256(text_of(e).encode()).hexdigest()[:16] for e in entries}
        vectors = {i: np.frombuffer(base64.b64decode(d["v"]), dtype=np.float16) for i, d in stored.items() if d["h"] == marks.get(i)}
        missing = [e for e in entries if e.id not in vectors]
        pending = max(len(missing) - MAX_NEW, 0)
        missing = missing[:MAX_NEW]
        made = embed([text_of(e) for e in missing])
        store.save_records(workspace, "vector", [
            (e.id, {"h": marks[e.id], "v": base64.b64encode(v.astype(np.float16).tobytes()).decode()}) for e, v in zip(missing, made)
        ])
        vectors |= {e.id: v for e, v in zip(missing, made)}
    scores = {}
    for entry in entries:
        words = _words(text_of(entry))
        shared = sum(_share_a_word([w], words) for w in asked) / len(asked) if asked else 0.0
        near = float(vectors[entry.id].astype(np.float32) @ query[0]) if entry.id in vectors else 0.0
        if near >= NEAR or shared >= 0.5:
            scores[entry.id] = near + shared
    return {"ids": sorted(scores, key=lambda i: -scores[i])[:LIMIT], "by_meaning": query is not None, "pending": pending}
