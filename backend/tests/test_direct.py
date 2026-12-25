"""Answers from the records without any AI: on the 25 invoices of business_set, whose sums were added by hand."""

import pytest

from app import direct
from app.business import build_report, judge
from app.products import Catalogue
from app.profit import build
from test_assistant import KEY, Model, app_with
from test_business import PROFILE, SET, TODAY

EXPENSES = [("e", {"date": "2026-11-02", "category": "Rent", "amount": "10000", "note": ""})]


def ask(question):
    judged = judge(SET, PROFILE)
    return direct.answer(question, judged, build_report(SET, PROFILE, 2026, TODAY), build(judged, Catalogue([]), EXPENSES, PROFILE, 2026, TODAY), PROFILE)


@pytest.mark.parametrize("question, parts", [
    ("Why did sales change last month?", ["Sales in November 2026 were ₹15,000, down 42.3% on the month before"]),
    ("Who is my best customer?", ["Your customers in 2026-27", "Lotus Hotel: ₹"]),
    ("Am I making a profit?", ["Profit in 2026-27 is ₹87,500: sales ₹1,59,000, less purchases ₹61,500, less expenses ₹10,000."]),
    ("Which invoices are not counted, and why?", ["x4.png: The invoice date could not be read.", "x1.png: The same invoice as s09.png."]),
    ("What did I buy, and from whom?", ["Your suppliers in 2026-27", "Salem Rice Mill: ₹"]),
    ("How much profit did I make in October?", ["October 2026 made a profit of ₹26,000 (sales ₹26,000, purchases ₹0, expenses ₹0)."]),
    ("How were sales in May?", ["May 2026 made a profit of ₹8,000 (sales ₹22,000, purchases ₹14,000, expenses ₹0)."]),
    ("How much did I spend on rent?", ["Rent: ₹10,000."]),
])
def test_the_question_is_answered_from_the_records(question, parts):
    text = "\n".join(ask(question))
    for part in parts:
        assert part in text, text


def test_a_question_it_does_not_understand_gets_no_made_up_answer():
    assert ask("What is the weather in Chennai?") == [] and ask("Tell me a joke") == []


def test_without_a_key_the_assistant_answers_and_sends_nothing(tmp_path):
    model = Model()
    client = app_with(tmp_path, model)
    body = client.post("/api/business/ask", json={"question": "Who is my best customer?"}).json()
    assert body["needs_key"] is True and any("Secret Customer: ₹500" in f for f in body["facts"])
    assert [e["number"] for e in client.post("/api/business/ask", json={"question": "What is on invoice A1?"}).json()["entries"]] == ["A1"]
    assert model.seen == []


def test_when_the_ai_fails_the_records_still_answer(tmp_path, monkeypatch):
    monkeypatch.setattr("app.llm.RETRY_AFTER", 0)
    body = app_with(tmp_path, Model(status=429)).post("/api/business/ask", json={"question": "Who is my best customer?"}, headers=KEY).json()
    assert body["answer"] is None and "rate limited" in body["problem"] and any("Secret Customer: ₹500" in f for f in body["facts"])


def test_a_good_ai_answer_needs_no_list_under_it(tmp_path):
    body = app_with(tmp_path, Model("Secret Customer is your best customer.")).post("/api/business/ask", json={"question": "Who is my best customer?"}, headers=KEY).json()
    assert body["answer"] and body["facts"] == []
