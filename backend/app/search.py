"""Find invoices by what they are about ("office furniture"), not only by exact words.

The meaning is taken from the item names and the departments the person gave them; the other party and the invoice number are
matched as words. A vector per document is kept encrypted (record kind "vector") and compared here, because a database cannot search what it
cannot read. It is made on the first search after an invoice arrives and renewed when the invoice's text changes.
"""

import base64
import hashlib

import numpy as np

from app.business import Entry
from app.db import Store
from app.embed import embed
from app.products import Catalogue, _share_a_word, _words

NEAR = 0.30  # cosine of a question and an invoice that is about it (tests/test_search.py)
MAX_NEW = 300  # vectors made in one request; the rest follow with the next search
LIMIT = 20


def _goods(entry: Entry, catalogue: Catalogue) -> str:
    names = dict.fromkeys(i[0] for i in entry.items)
    departments = dict.fromkeys(d for n in names if (d := catalogue.of(n).department))
    return ", ".join([*names, *departments])


def find(store: Store, workspace: str, entries: list[Entry], catalogue: Catalogue, question: str) -> dict:
    """{"ids": best first, "by_meaning": bool, "pending": invoices not looked at yet}."""
    entries = [e for e in entries if e.processing == "done"]
    goods = {e.id: text for e in entries if (text := _goods(e, catalogue))}
    asked = _words(question)
    query = embed([question])
    vectors: dict[str, np.ndarray] = {}
    pending = 0
    if query is not None:
        stored = dict(store.records(workspace, "vector"))
        marks = {i: hashlib.sha256(text.encode()).hexdigest()[:16] for i, text in goods.items()}
        vectors = {i: np.frombuffer(base64.b64decode(d["v"]), dtype=np.float16) for i, d in stored.items() if d["h"] == marks.get(i)}
        missing = [i for i in goods if i not in vectors]
        pending = max(len(missing) - MAX_NEW, 0)
        missing = missing[:MAX_NEW]
        made = embed([goods[i] for i in missing])
        store.save_records(workspace, "vector", [
            (i, {"h": marks[i], "v": base64.b64encode(v.astype(np.float16).tobytes()).decode()}) for i, v in zip(missing, made)
        ])
        vectors |= dict(zip(missing, made))
    scores = {}
    for entry in entries:
        party = entry.buyer if entry.section == "sale" else entry.seller
        words = _words(f"{goods.get(entry.id, '')} {party or ''}")
        shared = sum(_share_a_word([w], words) for w in asked) / len(asked) if asked else 0.0
        near = float(vectors[entry.id].astype(np.float32) @ query[0]) if entry.id in vectors else 0.0
        if entry.number and entry.number.lower() in question.lower().split():
            shared += 1  # the invoice number itself
        if near >= NEAR or shared >= 0.5:
            scores[entry.id] = near + shared
    return {"ids": sorted(scores, key=lambda i: -scores[i])[:LIMIT], "by_meaning": query is not None, "pending": pending}
