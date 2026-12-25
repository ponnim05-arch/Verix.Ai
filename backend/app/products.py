"""Which item names are the same product. The person decides; VERIX only suggests.

Every distinct name is a product of its own until the person joins it to another (record kind "product": a name and
the item names it covers). It is asked on the Profit and loss page, only when goods are bought under one name and sold under
another, because then the profit depends on it. Joining is asked once and remembered; "not the same" is remembered too
(kind "apart"). A suggestion needs a word in common and a close meaning, and never joins two pack sizes: 5 kg and 25 kg
of rice have different costs.
"""

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher

import numpy as np

from app.business import Judged

_PART = re.compile(r"[^\W\d_]+|\d+(?:\.\d+)?")
UNITS = frozenset(
    "kg kgs g gm gms gram grams mg l ltr ltrs litre litres liter ml cm mm m mtr mtrs meter metre ft feet inch inches in w kw v ah"
    " pcs pc pieces piece nos no pack packs pkt pages page pg gb tb mb gsm x".split()
)
FILLER = frozenset("the of and for with a an new".split())
MIN_MEANING = 0.5  # cosine of two names that share a word (measured: 'Rice 25kg' / 'Basmati Rice' 0.58)
MIN_WORDS = 0.6  # share of the shorter name's words, when the meaning model is not installed


def key(name: str) -> str:
    """The form in which two spellings of one name are equal: 'Basmati Rice 25KG' and 'basmati rice, 25 kg'."""
    return " ".join(_PART.findall(name.lower()))


def _size(name: str) -> frozenset[tuple[str, str]]:
    parts = key(name).split()
    return frozenset((n, u) for n, u in zip(parts, parts[1:]) if n[0].isdigit() and u in UNITS)


def _words(name: str) -> list[str]:
    return [p for p in key(name).split() if not p[0].isdigit() and p not in UNITS and p not in FILLER]


@dataclass
class Product:
    id: str | None  # None = not stored: one name on its own
    name: str
    keys: list[str] = field(default_factory=list)


class Catalogue:
    """The person's products, and a product for any other name."""

    def __init__(self, records: list[tuple[str, dict]]):
        self.products = [Product(i, d["name"], list(d["keys"])) for i, d in records]
        self._by_key: dict[str, Product] = {}
        for product in self.products:
            for k in product.keys:
                self._by_key.setdefault(k, product)

    def of(self, name: str) -> Product:
        k = key(name)
        if k not in self._by_key:
            self._by_key[k] = Product(None, name, keys=[k])
        return self._by_key[k]


def overview(judged: list[Judged], catalogue: Catalogue) -> list[dict]:
    """Every product on the counted invoices, the most sold first: what was sold and bought, before tax."""
    rows: dict[int, dict] = {}
    for j in judged:
        if j.reason is not None:
            continue
        sign = -1 if j.entry.kind == "credit_note" else 1
        for name, *_, net in j.entry.items:
            product = catalogue.of(name)
            row = rows.setdefault(id(product), {
                "id": product.id, "key": key(name), "name": product.name, "names": {},
                "sold": Decimal(0), "bought": Decimal(0),
            })
            row["names"].setdefault(key(name), name)
            row["sold" if j.entry.section == "sale" else "bought"] += sign * Decimal(net)
    out = sorted(rows.values(), key=lambda r: (-r["sold"], -r["bought"], r["name"].lower()))
    return [{**r, "sold": str(r["sold"]), "bought": str(r["bought"]), "names": [{"key": k, "name": n} for k, n in r["names"].items()]} for r in out]


def _share_a_word(a: list[str], b: list[str]) -> bool:
    return any(x == y or (min(len(x), len(y)) > 3 and SequenceMatcher(None, x, y).ratio() >= 0.85) for x in a for y in b)


def pairs(rows: list[dict], apart: set[frozenset[str]], embed: Callable[[list[str]], np.ndarray | None]) -> list[dict]:
    """Products that are probably the same and are bought under one name and sold under the other, the likeliest first:
    [{"a": {"key", "name", "keys"}, "b": ...}]. Each product is in one pair at most."""
    names = [r["name"] for r in rows]
    words = [_words(n) for n in names]
    bought, sold = [Decimal(r["bought"]) > 0 for r in rows], [Decimal(r["sold"]) > 0 for r in rows]
    vectors = embed([" ".join(w) or n for w, n in zip(words, names)]) if rows else None
    found = []
    for i in range(len(rows)):
        for j in range(i):
            if not any(bought[x] and not sold[x] and sold[y] or sold[x] and not bought[x] and bought[y] for x, y in ((i, j), (j, i))):
                continue
            a, b = _size(names[i]), _size(names[j])
            if (a and b and a != b) or not _share_a_word(words[i], words[j]):
                continue
            if any(frozenset((x["key"], y["key"])) in apart for x in rows[i]["names"] for y in rows[j]["names"]):
                continue
            if vectors is None:
                short = min(len(words[i]), len(words[j]))
                score, enough = len(set(words[i]) & set(words[j])) / short, MIN_WORDS
            else:
                score, enough = float(vectors[i] @ vectors[j]), MIN_MEANING
            if score >= enough:
                found.append((score, i, j))
    out, taken = [], set()
    for _, i, j in sorted(found, reverse=True):
        if not {i, j} & taken:
            taken |= {i, j}
            one, other = ({"key": rows[x]["key"], "name": names[x], "keys": [n["key"] for n in rows[x]["names"]]} for x in (j, i))
            out.append({"a": one, "b": other})
    return out


def save(records: list[tuple[str, dict]], keys: list[str], name: str) -> tuple[list[tuple[str, dict]], list[str]]:
    """Make `keys` one product. Returns (records to write, record ids to delete): the names leave any other product, and
    a product left without names is gone."""
    write, gone = [], []
    wanted = set(keys)
    keep = next((i for i, d in records if wanted & set(d["keys"])), None) or uuid.uuid4().hex
    for record_id, data in records:
        if record_id == keep:
            continue
        rest = [k for k in data["keys"] if k not in wanted]
        if not rest:
            gone.append(record_id)
        elif len(rest) < len(data["keys"]):
            write.append((record_id, {**data, "keys": rest}))
    write.append((keep, {"name": name, "keys": sorted(wanted)}))
    return write, gone
