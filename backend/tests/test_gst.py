"""The official GST passages and the search over them."""

import json
import re

import pytest

from app import embed, gst
from gst_questions import FRESH, OUTSIDE, SECOND, TUNING

needs_model = pytest.mark.skipif(not embed.available(), reason="the search model is not installed")


def hit(question, needed):
    return any(n.lower() in f"{p['heading']} {p['text']}".lower() for p in gst.search(question) for n in needed)


def test_every_passage_names_an_official_source_and_a_date():
    passages = json.loads((gst.FOLDER / "passages.json").read_text(encoding="utf-8"))
    assert len(passages) > 400 and len(passages) == len(gst._data()[1])
    for p in passages:
        assert re.match(r"https://(taxinformation\.cbic\.gov\.in|tutorial\.gst\.gov\.in|gstcouncil\.gov\.in|www\.pib\.gov\.in)/", p["url"])
        assert re.fullmatch(r"\d{4}-\d\d-\d\d", p["as_of"]) and p["text"].strip()


@needs_model
def test_the_right_passage_is_found_for_most_questions():
    """Measured, not hoped for: with the cut-off, 37 of the 40 questions find a passage that holds the answer."""
    missed = [q for q, needed in [*TUNING, *SECOND, *FRESH] if not hit(q, needed)]
    assert len(missed) <= 5, missed
    assert sum(hit(q, n) for q, n in FRESH) >= 8


@needs_model
@pytest.mark.parametrize("question", OUTSIDE)
def test_a_question_about_something_else_finds_nothing(question):
    assert gst.search(question) == []


def test_without_the_model_words_are_matched(monkeypatch):
    monkeypatch.setattr(gst, "embed", lambda texts: None)
    assert hit("What is the due date of GSTR-3B?", ("20th",))
    assert gst.search("How do I cook biryani?") == []
