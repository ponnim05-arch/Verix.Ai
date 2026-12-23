"""Find the official GST passages that answer a question (the retrieval half of RAG).

Meaning (the small model of app.embed) and shared rare words are added up. When nothing is close enough the answer is
"not in the documents", never the nearest passage. The passages and their vectors are built by
scripts/build_gst_passages.py from pages of the CBIC, the GST portal, the GST Council and PIB.
"""

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.embed import embed

FOLDER = Path(__file__).parent
WORD_WEIGHT = 0.35
MAIN_RULE = 0.06  # the first passage of a section states the rule, the later ones its exceptions
ENOUGH = 0.585 # with the model; found on the tuning questions of tests/gst_questions.py
ENOUGH_WORDS = 0.55  # share of the question's rare words, when the model is not installed
_WORD = re.compile(r"[a-z]+[a-z0-9-]*|\d+")
_COMMON = frozenset(
    "a an and any are as at be by can do does for from gst has have how i if in is it its me my not of on or our should so than that"
    " the their there this to under up was we what when where which who whom why will with would you your much many need must".split()
)
# What a shopkeeper writes -> what the documents write.
_SAME = {
    "bill": "invoice", "bills": "invoice", "itc": "credit", "eway": "e-way", "limit": "threshold", "register": "registration",
    "registered": "registration", "shop": "supplier", "fine": "fee", "penalty": "fee", "deadline": "due", "last": "due", "luxury": "sin",
    "gstr1": "gstr-1", "gstr3b": "gstr-3b", "yearly": "annual", "customer": "recipient", "buyer": "recipient",
    "drink": "beverage", "drinks": "beverage", "staff": "employee", "late": "delayed", "dealer": "person", "dealers": "person", "car": "vehicle",
    "cars": "vehicle", "vehicles": "vehicle", "details": "particulars", "states": "inter-state", "sell": "supply", "sold": "supply",
    "selling": "supply", "sale": "supply", "sales": "supply", "claim": "credit", "transport": "movement", "staffs": "employee",
}


def _terms(text: str) -> list[str]:
    out = []
    for word in _WORD.findall(text.lower().replace("e way", "e-way").replace("gstr 1", "gstr-1").replace("gstr 3b", "gstr-3b")):
        if word in _COMMON:
            continue
        word = _SAME.get(word, word)
        out.append(word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word)
    return out


@lru_cache(maxsize=1)
def _data() -> tuple[list[dict], np.ndarray, list[set[str]], dict[str, float], np.ndarray]:
    passages = json.loads((FOLDER / "passages.json").read_text(encoding="utf-8"))
    vectors = np.load(FOLDER / "vectors.npy").astype(np.float32)
    words = [set(_terms(f"{p['source']} {p['heading']} {p['text']}")) for p in passages]
    seen = Counter(w for ws in words for w in ws)
    rare = {w: math.log(1 + len(passages) / n) for w, n in seen.items()}
    first = np.array([MAIN_RULE if p["source"].startswith("CGST") and (not i or passages[i - 1]["source"] != p["source"]) else 0.0
                      for i, p in enumerate(passages)], dtype=np.float32)
    return passages, vectors, words, rare, first


def search(question: str, limit: int = 5) -> list[dict]:
    """The passages that speak about the question, best first, each with its `score`; [] when none does."""
    passages, vectors, words, rare, first = _data()
    asked = dict.fromkeys(_terms(question))
    weight = {w: rare.get(w, math.log(1 + len(passages))) for w in asked}
    whole = sum(weight.values()) or 1.0
    shared = np.array([sum(weight[w] for w in asked if w in ws) / whole for ws in words], dtype=np.float32)
    query = embed([question])
    score, enough = (shared, ENOUGH_WORDS) if query is None else (vectors @ query[0] + WORD_WEIGHT * shared + first, ENOUGH)
    order = np.argsort(-score)[: limit * 2]
    if not asked or score[order[0]] < enough:
        return []
    found = [int(i) for i in order if score[i] >= max(enough - 0.1, score[order[0]] - 0.25)][:limit]
    # an exception of a section makes no sense without the rule itself: the best section brings its first passage
    best = passages[found[0]]["source"]
    opening = next(i for i, p in enumerate(passages) if p["source"] == best)
    if first[opening] and opening not in found:
        found = [found[0], opening, *found[1:]][:limit]
    return [{**passages[i], "score": round(float(score[i]), 3)} for i in found]
