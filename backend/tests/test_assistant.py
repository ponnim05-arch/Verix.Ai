"""Insights by code, and AI answers that are checked before they are shown. No test calls a real model."""

import json
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from app import assistant, dossier, insights
from app.business import build_report, judge
from app.insights import money
from app.main import create_app
from app.products import Catalogue
from app.profit import build
from app.recovery import NullVisionProvider
from docfactory import store_doc, verified
from app.schema import Item
from test_business import PROFILE
from test_profit import TODAY, deal

KEY = {"X-Vision-Provider": "openrouter", "X-Vision-Key": "sk-test-key-12345"}


def trade():
    """October to November: sales fall because of rice; the fan rises."""
    entries = [
        deal("purchase", "2026-04-02", ("Rice", "100", "5000"), ("Oil", "100", "8000"), ("Fan", "10", "10000")),
        deal("sale", "2026-10-05", ("Rice", "20", "2000"), ("Oil", "5", "600"), ("Fan", "1", "1500")),
        deal("sale", "2026-11-05", ("Rice", "5", "500"), ("Oil", "5", "650"), ("Fan", "1", "1600")),
    ]
    judged = judge(entries, PROFILE)
    report = build_report(entries, PROFILE, 2026, TODAY)
    return judged, report, build(judged, Catalogue([]), [], PROFILE, 2026, TODAY)


def test_the_explanation_names_the_cause():
    texts = [s["text"] for s in insights.explain(*trade())]
    assert texts[0] == "Sales in November 2026 were ₹2,750, down 32.9% on the month before (₹4,100 in October 2026)."
    assert "The product that fell most is Rice: from ₹2,000 to ₹500." in texts
    assert "The customer who changed most is Lotus Hotel: ₹1,350 less than the month before." in texts
    assert "November 2026 made a profit of ₹1,100." in texts  # 2750 - (5*50 + 5*80 + 1*1000)
    assert ("Profit in 2026-27 is ₹2,800: sales ₹6,850, less purchases ₹23,000, plus ₹18,950 of stock not sold yet." in texts)  # 75*50 + 90*80 + 8*1000
    assert texts[-1] == "The best-selling product of 2026-27 is Fan: ₹3,100."


def test_a_loss_is_called_a_loss():
    entries = [deal("purchase", "2026-11-05", ("Paper", "5", "500")), deal("sale", "2026-11-05", ("Rice", "5", "400"))]
    judged = judge(entries, PROFILE)
    made = build(judged, Catalogue([]), [("e", {"date": "2026-11-30", "category": "Rent", "amount": "50.00"})], PROFILE, 2026, TODAY)
    said = insights.explain(judged, build_report(entries, PROFILE, 2026, TODAY), made)
    assert {"tone": "down", "text": "November 2026 made a loss of ₹150."} in said
    assert {"tone": "down", "text": "Loss in 2026-27 is ₹150: sales ₹400, less purchases ₹500, less expenses ₹50."} in said


def test_one_month_is_not_a_trend():
    entries = [deal("sale", "2026-11-05", ("Rice", "5", "500"))]
    judged = judge(entries, PROFILE)
    said = insights.explain(judged, build_report(entries, PROFILE, 2026, TODAY), build(judged, Catalogue([]), [], PROFILE, 2026, TODAY))
    assert said[0]["text"] == "Sales in November 2026 were ₹500. There is no earlier month to compare with yet."
    assert not any(s["tone"] == "down" for s in said)


@pytest.mark.parametrize("value, currency, shown", [
    ("159000.00", "INR", "₹1,59,000"), ("12345678.5", "INR", "₹1,23,45,678.50"), ("-500", "INR", "-₹500"), ("999", "INR", "₹999"),
    ("159000.00", "USD", "159,000 USD"),
])
def test_money(value, currency, shown):
    assert money(Decimal(value), currency) == shown


# --- numbers

@pytest.mark.parametrize("answer, extra", [
    ("Sales were ₹2,750 in November 2026.", []), ("Sales were 2750.00.", []), ("Sales fell by 1,350.", ["1,350"]),
    ("The limit is 40 lakh [1].", []), ("You have 180 days [2].", []), ("It is 41 lakh [1].", ["41"]),
])
def test_invented_numbers_are_found(answer, extra):
    given = "November 2026: sales 2750.00. forty lakh rupees. one hundred and eighty days"
    assert assistant.invented(answer, given) == extra


RECORDS = """October 2026: sales 72000.00
Customer Lotus Hotel: 4 invoices, 69400.00 before tax
Customer Vetri Stores: 1 invoices, 32000.00 before tax
s03.png: invoice AT-503, sale to Lotus Hotel, 5 October 2026, before tax 30200.00"""
NAMES = {"Lotus Hotel", "Vetri Stores", "AT-503"}


@pytest.mark.parametrize("answer, wrong", [
    ("Lotus Hotel is the best customer with ₹69,400.", 0), ("Vetri Stores bought for ₹69,400.", 1), ("AT-503 is for ₹32,000.", 1),
    ("Lotus Hotel paid ₹30,200 on 5 October 2026 (AT-503).", 0), ("Vetri Stores bought ₹32,000 of the ₹72,000 in October.", 0),
    ("Lotus Hotel: ₹69,400. Vetri Stores: ₹32,000.", 0), ("The largest invoice is ₹30,200.", 0),
])
def test_an_amount_must_belong_to_the_one_it_is_said_of(answer, wrong):
    assert len(assistant.misplaced(answer, RECORDS, NAMES)) == wrong


@pytest.mark.parametrize("answer", ["Invoices from 5 October to 6 November.", "From 2025 to 2026.", "Invoices from AT-501 to AT-507."])
def test_a_range_is_not_a_change(answer):
    assert assistant.untrue_changes(answer, "") == []


def test_changes_are_given_for_the_month_that_is_asked():
    judged, report, profit = trade()
    customers = dossier.parties(judged, "sale", 4)[2026]
    text = assistant.figures(report, report, profit, [], customers, dossier.months_asked("Why did sales rise in October?"))
    assert "Changes, September 2026 to October 2026, the largest first:\nTotal sales rose from 0.00 to 4100.00." in text
    assert "Customer Lotus Hotel fell from 4100.00 to 2750.00." in text


@pytest.mark.parametrize("question, year", [
    ("How were sales in May 2026?", 2026), ("And in February 2026?", 2025), ("Sales of 2025?", 2025), ("Sales of 1999?", None), ("Why?", None),
])
def test_the_year_of_a_question(question, year):
    assert dossier.year_asked(question, [2025, 2026], 4) == year


GIVEN = "Product Grocery fell from 2600.00 to 1150.00.\nProduct Oil rose from 600.00 to 650.00. Product Oil: sales 1250.00"


@pytest.mark.parametrize("answer, untrue", [
    ("Grocery fell from 2600.00 to 1150.00.", 0), ("Grocery sales dropped from ₹2,600 in October 2026 to ₹1,150 in November 2026.", 0),
    ("Oil sales fell from 600.00 to 1250.00 but not enough.", 1),  # a free model really wrote this
    ("Oil fell from 600.00 to 650.00.", 1), ("Grocery rose from 1150.00 to 2600.00.", 1), ("Grocery was 1150.00.", 0),
    ("Grocery dropped from 2600.00 in October to 1150.00 in November, and Oil rose from 600.00 to 650.00.", 0),
])
def test_two_real_numbers_can_still_be_a_false_sentence(answer, untrue):
    assert len(assistant.untrue_changes(answer, GIVEN)) == untrue


def test_the_changes_are_given_as_finished_sentences():
    judged, report, profit = trade()
    text = assistant.figures(report, report, profit, [])
    assert "Changes, October 2026 to November 2026, the largest first:\nProduct Rice fell from 2000.00 to 500.00.\nTotal sales fell from 4100.00 to 2750.00." in text
    assert "November 2026: profit 1100.00 (sales 2750.00, purchases 0.00, change in unsold stock -1650.00, expenses 0.00)" in text
    assert assistant.untrue_changes("Rice fell from 2000.00 to 500.00. Total sales fell from ₹4,100 to ₹2,750.", text) == []


# --- answers

def replies(*texts):
    asked = []

    def ask(system, user):
        asked.append((system, user))
        return texts[min(len(asked), len(texts)) - 1], None

    return ask, asked


def test_a_business_answer_with_an_invented_number_is_asked_again_then_dropped():
    ask, asked = replies("Sales fell by 999.", "Sales were 2750.00.")
    assert assistant.about_business("Why?", "sales 2750.00", ask) == {"answer": "Sales were 2750.00.", "problem": None}
    assert "999" in asked[1][1]
    ask, asked = replies("Sales fell by 999.")
    result = assistant.about_business("Why?", "sales 2750.00", ask)
    assert result["answer"] is None and "did not match" in result["problem"] and len(asked) == 2


PASSAGES = [{"source": "Act", "url": "u", "as_of": "2026-01-01", "heading": "H", "text": "The limit is forty lakh rupees.", "score": 1.0}]


@pytest.mark.parametrize("reply, answer, found", [
    ("The limit is 40 lakh rupees [1].", "The limit is 40 lakh rupees [1].", True),
    ("The limit is 40 lakh rupees.", None, True),  # no source
    ("The limit is 40 lakh rupees [7].", None, True),  # a source that does not exist
    ("The limit is 50 lakh rupees [1].", None, True),  # another number
    ("NOT_IN_DOCUMENTS", None, False),
])
def test_a_gst_answer_needs_a_real_source(reply, answer, found):
    result = assistant.about_gst("What is the limit?", PASSAGES, replies(reply)[0])
    assert (result["answer"], result["found"]) == (answer, found)
    assert result["sources"]  # the passages are shown whenever there is no checked answer


def test_without_a_key_the_passages_speak_and_nothing_found_says_so():
    assert assistant.about_gst("q", PASSAGES, None)["sources"][0]["text"].startswith("The limit")
    assert assistant.about_gst("q", [], None) == {"answer": None, "problem": None, "found": False, "sources": []}


# --- over the API

class Model:
    def __init__(self, reply="ok", status=200):
        self.reply, self.status, self.seen = reply, status, []
        self.client = httpx.Client(transport=httpx.MockTransport(self.answer))

    def answer(self, request):
        self.seen.append((str(request.url), dict(request.headers), json.loads(request.content)))
        return httpx.Response(self.status, json={"choices": [{"message": {"content": self.reply}}]})


def app_with(tmp_path, model):
    app = create_app(inline_jobs=True, data_dir=tmp_path / "d", vision=NullVisionProvider(), http_client=model.client)
    client = TestClient(app)
    client.get("/api/health")
    store_doc(client, app, [verified("invoice_number", "A1"), verified("date", "05-05-2026"), verified("customer_name", "Secret Customer"),
                            verified("tax", "0.00"), verified("total", "500.00")], section="sale", currency="INR",
              items=[Item(name="Rice", quantity="5", amount="500.00", net="500.00")])
    return client


def test_a_question_uses_a_free_model_and_the_persons_key_only_for_the_call(tmp_path, caplog):
    model = Model("Sales in May 2026 were 500.00.")
    client = app_with(tmp_path, model)
    body = client.post("/api/business/ask", json={"question": "How were sales?"}, headers=KEY).json()
    assert body == {"answer": "Sales in May 2026 were 500.00.", "problem": None, "needs_key": False, "facts": [], "entries": []}
    [(url, headers, sent)] = model.seen
    assert url == "https://openrouter.ai/api/v1/chat/completions" and headers["authorization"] == "Bearer sk-test-key-12345"
    assert all(m.endswith(":free") for m in sent["models"])
    assert "sk-test" not in json.dumps(sent)
    assert "sk-test" not in caplog.text


def test_the_assistant_reads_every_record_and_links_the_invoices_it_speaks_of(tmp_path):
    model = Model("Invoice A1 for Secret Customer is 500.00.")
    client = app_with(tmp_path, model)
    client.post("/api/business/expenses", json={"date": "2026-05-06", "category": "Rent", "amount": "120", "note": "shop"})
    store_doc(client, client.app, [verified("invoice_number", "B7"), verified("vendor_name", "Mill"), verified("total", "90.00")], filename="b7.png")
    body = client.post("/api/business/ask", json={"question": "What is on invoice A1?"}, headers=KEY).json()
    assert [e["number"] for e in body["entries"]] == ["A1"]
    sent = model.seen[0][2]["messages"][1]["content"]
    for part in ("Customer Secret Customer: 1 invoices, 500.00 before tax", "items: Rice x 5 = 500.00", "Rent 120", "NOT COUNTED: Not sorted",
                 "Everything VERIX read on invoice.png", "invoice.png invoice number: A1 [verified"):
        assert part in sent, part


def test_the_assistant_never_reads_another_persons_files(tmp_path):
    model = Model("ok")
    other = TestClient(app_with(tmp_path, model).app)
    other.get("/api/health")
    other.post("/api/business/ask", json={"question": "What is on invoice A1 of Secret Customer?"}, headers=KEY)
    records = model.seen[0][2]["messages"][1]["content"].split("Question:")[0]
    assert "Secret Customer" not in records and "A1" not in records and "holds 0 documents" in records


def test_a_long_list_is_cut_and_says_so(monkeypatch):
    judged, _, profit = trade()
    monkeypatch.setattr(dossier, "MAX_LIST", 150)
    text, _ = dossier.write(judged, PROFILE, profit, [], [], dict.fromkeys(("verified", "healed", "filled", "not_recoverable"), 0), {}, [])
    assert "of 3 documents (the other" in text


def test_without_a_key_nothing_is_sent(tmp_path):
    model = Model()
    client = app_with(tmp_path, model)
    assert client.post("/api/business/ask", json={"question": "How were sales?"}).json()["needs_key"] is True
    body = client.post("/api/gst/ask", json={"question": "What is the due date of GSTR-3B?"}).json()
    assert body["needs_key"] is True and body["found"] is True and "20th" in " ".join(s["text"] for s in body["sources"])
    assert model.seen == []


@pytest.mark.parametrize("status, words", [(401, "the key was rejected"), (429, "rate limited"), (500, "provider returned an error")])
def test_a_provider_failure_is_said_plainly_and_gst_still_shows_its_passages(tmp_path, status, words):
    client = app_with(tmp_path, Model(status=status))
    assert words in client.post("/api/business/ask", json={"question": "How were sales?"}, headers=KEY).json()["problem"]
    gst_body = client.post("/api/gst/ask", json={"question": "What is the due date of GSTR-3B?"}, headers=KEY).json()
    assert words in gst_body["problem"] and gst_body["sources"]


@pytest.mark.parametrize("body", [{}, {"question": "a"}, {"question": "x" * 301}, {"question": "How?", "system": "x"}])
def test_question_input_is_checked(tmp_path, body):
    client = app_with(tmp_path, Model())
    for path in ("/api/business/ask", "/api/gst/ask", "/api/business/search"):
        assert client.post(path, json=body).status_code == 422


def test_a_busy_provider_is_asked_once_more(tmp_path, monkeypatch):
    monkeypatch.setattr("app.llm.RETRY_AFTER", 0)
    model = Model(status=502)
    body = app_with(tmp_path, model).post("/api/business/ask", json={"question": "How were sales?"}, headers=KEY).json()
    assert len(model.seen) == 2 and "HTTP 502" in body["problem"]


def test_insights_over_the_api(tmp_path):
    body = app_with(tmp_path, Model()).get("/api/business/insights").json()
    assert body["label"] == "2026-27" and body["sentences"][0]["text"].startswith("Sales in May 2026 were ₹500.")


def test_questions_are_limited(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.QUESTIONS_PER_10MIN", 2)
    client = app_with(tmp_path, Model())
    codes = [client.post("/api/gst/ask", json={"question": "What is GST?"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
