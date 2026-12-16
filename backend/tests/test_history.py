import os
import uuid

import pytest

from app.crypto import Vault
from app.db import Store
from app.history import (
    HistoryDoc,
    HistoryFill,
    fits,
    load_history,
    lookup,
    normalise_name,
)
from app.schema import Attempt, DocumentResult, Evidence, FieldRecord, FieldStatus
from app.sqlite_backend import SqliteBackend

WS_A, WS_B = "a" * 64, "b" * 64
GSTIN, OTHER_GSTIN = "27AAPFU0939F1ZV", "29ABCDE1234F1Z5"
ACME = {"vendor_name": "Acme Traders Pvt Ltd", "vendor_address": "12 MG Road, Pune 411001",
        "vendor_phone": "+91 20 5551 0142", "vendor_email": "accounts@acme.in", "gstin": GSTIN,
        "customer_name": "Bharat Office"}


def doc(doc_id, **fields):
    return HistoryDoc(doc_id, {**ACME, **fields})


def test_normalise_name():
    assert normalise_name("  M/s. ACME  Traders, Pvt. Ltd. ") == "m s acme traders"
    assert normalise_name("Acme Traders Private Limited") == normalise_name("acme traders PVT LTD") == "acme traders"
    assert normalise_name("Sharma & Co.") == normalise_name("Sharma and company".replace(" and", " &")) == "sharma"
    assert normalise_name("Acme LLP Inc") == "acme"
    assert normalise_name("") == ""


def test_gstin_match_one_document_fills_a_missing_name():
    fill = lookup([doc("d1")], {"gstin": GSTIN, "vendor_name": None}, "vendor_name")
    assert fill == HistoryFill("Acme Traders Pvt Ltd", ["d1"], "tax_id")


def test_gstin_match_fills_any_fillable_field():
    docs = [doc("d1")]
    current = {"gstin": GSTIN}
    for field in ("vendor_address", "vendor_phone", "vendor_email", "customer_name"):
        assert lookup(docs, current, field).value == ACME[field]


def test_name_and_phone_needs_two_documents():
    current = {"vendor_name": "ACME TRADERS PRIVATE LIMITED", "vendor_phone": "9120 5551 0142", "gstin": None}
    assert lookup([doc("d1")], current, "vendor_email") is None
    fill = lookup([doc("d2"), doc("d1")], current, "vendor_email")
    assert fill == HistoryFill("accounts@acme.in", ["d2", "d1"], "name_phone")


def test_name_and_address_needs_two_documents():
    current = {"vendor_name": "Acme Traders", "vendor_address": "12, M.G. Road Pune 411001"}
    assert lookup([doc("d1")], current, "customer_name") is None
    fill = lookup([doc("d2"), doc("d1")], current, "customer_name")
    assert fill.rule == "name_address" and fill.source_documents == ["d2", "d1"]


def test_name_alone_never_matches():
    docs = [doc("d2"), doc("d1")]
    assert lookup(docs, {"vendor_name": "Acme Traders Pvt Ltd"}, "vendor_email") is None
    assert lookup(docs, {"vendor_name": "Acme Traders", "vendor_address": "Elsewhere 1", "vendor_phone": "999"},
                  "vendor_email") is None


def test_same_name_different_gstin_does_not_match():
    docs = [doc("d2", gstin=OTHER_GSTIN), doc("d1", gstin=OTHER_GSTIN)]
    current = {"gstin": GSTIN, "vendor_name": "Acme Traders", "vendor_phone": ACME["vendor_phone"]}
    assert lookup(docs, current, "vendor_email") is None
    # an unreadable GSTIN does not rule a document out
    assert lookup(docs, {"gstin": None, "vendor_name": "Acme Traders", "vendor_phone": ACME["vendor_phone"]},
                  "vendor_email").value == "accounts@acme.in"


def test_gstin_of_another_vendor_matches_nothing():
    assert lookup([doc("d1", gstin=OTHER_GSTIN)], {"gstin": GSTIN}, "vendor_name") is None


def test_newest_two_disagree_gives_no_fill():
    docs = [doc("d3", vendor_address="1 New Street"), doc("d2", vendor_address="2 Old Street"), doc("d1")]
    assert lookup(docs, {"gstin": GSTIN}, "vendor_address") is None
    current = {"vendor_name": "Acme Traders", "vendor_phone": ACME["vendor_phone"]}
    assert lookup(docs, current, "vendor_address") is None


def test_newest_two_agree_on_a_changed_address_newest_wins():
    docs = [doc("d4", vendor_address="1 New Street"), doc("d3", vendor_address="1 new street."),
            doc("d2"), doc("d1")]
    fill = lookup(docs, {"gstin": GSTIN}, "vendor_address")
    assert fill == HistoryFill("1 New Street", ["d4", "d3"], "tax_id")


def test_only_one_gstin_document_with_the_field_is_enough_even_if_older_ones_lack_it():
    docs = [doc("d2", vendor_address="1 New Street"), HistoryDoc("d1", {"gstin": GSTIN})]
    assert lookup(docs, {"gstin": GSTIN}, "vendor_address").source_documents == ["d2"]


def test_never_fills_invoice_number_date_or_amounts():
    docs = [HistoryDoc("d2", {**ACME, "invoice_number": "INV-1", "date": "2025-01-01", "total": "10.00"}),
            HistoryDoc("d1", {**ACME, "invoice_number": "INV-1", "date": "2025-01-01", "total": "10.00"})]
    current = {"gstin": GSTIN, "vendor_name": "Acme Traders", "vendor_phone": ACME["vendor_phone"]}
    for field in ("invoice_number", "date", "total", "subtotal", "tax", "tax_rate", "discount", "shipping"):
        assert lookup(docs, current, field) is None


def test_clearly_read_conflicting_current_value_wins():
    current = {"gstin": GSTIN, "vendor_name": "Different Name Ltd"}
    assert lookup([doc("d1")], current, "vendor_name") is None


def test_clearly_read_agreeing_current_value_is_confirmed():
    current = {"gstin": GSTIN, "vendor_name": "ACME TRADERS PRIVATE LIMITED"}
    assert lookup([doc("d1")], current, "vendor_name").value == "Acme Traders Pvt Ltd"


def test_unclear_current_value_is_constrained_by_its_visible_characters():
    current = {"gstin": GSTIN, "vendor_phone": "+91 20 5551 01?2"}
    assert lookup([doc("d1")], current, "vendor_phone").value == "+91 20 5551 0142"
    assert lookup([doc("d1")], {"gstin": GSTIN, "vendor_phone": "+91 20 5551 99?2"}, "vendor_phone") is None


def test_missing_vendor_name_can_be_filled_from_phone_and_address_with_two_documents():
    current = {"vendor_name": None, "gstin": None, "vendor_phone": "+912055510142",
               "vendor_address": "12 MG Road Pune 411001"}
    assert lookup([doc("d1")], current, "vendor_name") is None
    fill = lookup([doc("d2"), doc("d1")], current, "vendor_name")
    assert fill is not None and fill.value == "Acme Traders Pvt Ltd" and fill.source_documents == ["d2", "d1"]


def test_missing_vendor_name_from_phone_alone_is_not_enough():
    current = {"vendor_name": "", "vendor_phone": "+912055510142"}
    assert lookup([doc("d2"), doc("d1")], current, "vendor_name") is None


def test_unclear_vendor_name_is_not_used_as_an_identity():
    current = {"vendor_name": "Ac?e Traders", "gstin": None, "vendor_phone": ACME["vendor_phone"]}
    assert lookup([doc("d2"), doc("d1")], current, "vendor_email") is None  # name unusable: name+phone cannot match
    full = {**current, "vendor_address": ACME["vendor_address"]}
    assert lookup([doc("d2"), doc("d1")], full, "vendor_name").value == "Acme Traders Pvt Ltd"


def test_missing_gstin_is_filled_by_name_and_phone_with_two_documents():
    current = {"gstin": None, "vendor_name": "Acme Traders", "vendor_phone": ACME["vendor_phone"]}
    assert lookup([doc("d1")], current, "gstin") is None
    assert lookup([doc("d2"), doc("d1")], current, "gstin").value == GSTIN


def test_phone_cannot_identify_itself():
    current = {"gstin": None, "vendor_name": "Acme Traders", "vendor_phone": None, "vendor_address": None}
    assert lookup([doc("d2"), doc("d1")], current, "vendor_phone") is None
    current["vendor_address"] = ACME["vendor_address"]
    assert lookup([doc("d2"), doc("d1")], current, "vendor_phone").value == ACME["vendor_phone"]


def test_empty_docs_returns_none():
    assert lookup([], {"gstin": GSTIN}, "vendor_name") is None
    assert lookup([], {}, "vendor_name") is None


def test_documents_without_the_field_are_ignored():
    docs = [HistoryDoc("d1", {"gstin": GSTIN})]
    assert lookup(docs, {"gstin": GSTIN}, "vendor_name") is None


def test_fits():
    assert fits("2,5?0", "2,500")
    assert not fits("2,5?0", "25,000")
    assert not fits("2,5?0", "2,600")
    assert fits("2,500", "2,500")
    assert fits("??", "ab") and not fits("??", "abc")
    assert fits("", "")


# --- load_history against a real store --------------------------------------------------------------------


def make_doc(fields: dict[str, tuple[FieldStatus, str | None]], doc_id=None) -> DocumentResult:
    records = []
    for name, (status, value) in fields.items():
        if status is FieldStatus.VERIFIED:
            records.append(FieldRecord(field=name, original_value=value, final_value=value, status=status, method="ocr"))
        elif status is FieldStatus.HEALED:
            records.append(FieldRecord(field=name, original_value="x", final_value=value, status=status, method="vision_model",
                                       recovery_history=[Attempt(attempt=1, method="vision_model", result=value, confidence=None)]))
        elif status is FieldStatus.DERIVED:
            records.append(FieldRecord(field=name, original_value=None, final_value=value, status=status, method="derive",
                                       evidence=Evidence(kind="formula", formula="f", inputs={"a": "1"})))
        elif status is FieldStatus.FROM_HISTORY:
            records.append(FieldRecord(field=name, original_value=None, final_value=value, status=status, method="history",
                                       evidence=Evidence(kind="history", source_documents=["z"])))
        else:
            records.append(FieldRecord(field=name, original_value=None, final_value=None, status=status, reason="gone"))
    return DocumentResult(id=doc_id or uuid.uuid4().hex, filename="i.png", fields=records, rule_results=[])


@pytest.fixture
def store(tmp_path):
    return Store(SqliteBackend(tmp_path / "s.sqlite3", Vault(os.urandom(32))))


def test_load_history_keeps_only_verified_non_empty_fields(store):
    V = FieldStatus.VERIFIED
    d = make_doc({"gstin": (V, GSTIN), "vendor_name": (FieldStatus.HEALED, "Healed Name"),
                  "vendor_address": (FieldStatus.DERIVED, "Derived Addr"),
                  "vendor_phone": (FieldStatus.FROM_HISTORY, "123"),
                  "vendor_email": (FieldStatus.NOT_RECOVERABLE, None),
                  "customer_name": (V, "   ")})
    store.save(WS_A, d, b"png")
    [h] = load_history(store, WS_A, "other", 100)
    assert h == HistoryDoc(d.id, {"gstin": GSTIN})


def test_load_history_is_workspace_scoped(store):
    mine = make_doc({"gstin": (FieldStatus.VERIFIED, GSTIN)})
    theirs = make_doc({"gstin": (FieldStatus.VERIFIED, OTHER_GSTIN)})
    store.save(WS_A, mine, b"1")
    store.save(WS_B, theirs, b"2")
    assert [h.doc_id for h in load_history(store, WS_A, "x", 100)] == [mine.id]
    assert [h.doc_id for h in load_history(store, WS_B, "x", 100)] == [theirs.id]
    assert load_history(store, "c" * 64, "x", 100) == []


def test_history_is_workspace_scoped_through_lookup(store):
    for _ in range(2):
        store.save(WS_B, make_doc({"gstin": (FieldStatus.VERIFIED, GSTIN), "vendor_name": (FieldStatus.VERIFIED, "Acme")}), b"x")
    assert lookup(load_history(store, WS_A, "new", 100), {"gstin": GSTIN}, "vendor_name") is None
    assert lookup(load_history(store, WS_B, "new", 100), {"gstin": GSTIN}, "vendor_name").value == "Acme"


def test_load_history_excludes_the_current_document_and_is_newest_first(store):
    docs = [make_doc({"gstin": (FieldStatus.VERIFIED, GSTIN)}) for _ in range(4)]
    for d in docs:
        store.save(WS_A, d, b"x")
    newest_first = [s.id for s in store.list(WS_A)]
    assert [h.doc_id for h in load_history(store, WS_A, docs[0].id, 100)] == [i for i in newest_first if i != docs[0].id]


def test_load_history_scans_only_the_newest_limit_documents(store):
    docs = [make_doc({"gstin": (FieldStatus.VERIFIED, GSTIN)}) for _ in range(5)]
    for d in docs:
        store.save(WS_A, d, b"x")
    newest_first = [s.id for s in store.list(WS_A)]
    assert [h.doc_id for h in load_history(store, WS_A, "none", 2)] == newest_first[:2]
    assert load_history(store, WS_A, "none", 0) == []


def test_load_history_skips_a_row_that_fails_to_load(store, monkeypatch):
    good = make_doc({"gstin": (FieldStatus.VERIFIED, GSTIN)})
    bad = make_doc({"gstin": (FieldStatus.VERIFIED, GSTIN)})
    store.save(WS_A, bad, b"x")
    store.save(WS_A, good, b"x")
    real_get = store.get

    def flaky(workspace, doc_id):
        if doc_id == bad.id:
            raise ValueError("corrupt row")
        return real_get(workspace, doc_id)

    monkeypatch.setattr(store, "get", flaky)
    assert [h.doc_id for h in load_history(store, WS_A, "none", 100)] == [good.id]


def test_load_history_skips_a_document_that_vanished(store, monkeypatch):
    d = make_doc({"gstin": (FieldStatus.VERIFIED, GSTIN)})
    store.save(WS_A, d, b"x")
    monkeypatch.setattr(store, "get", lambda workspace, doc_id: None)
    assert load_history(store, WS_A, "none", 100) == []


def test_disagreeing_gstin_documents_are_not_overridden_by_the_weaker_name_rule():
    docs = [doc("d4", vendor_address="1 New Street"), doc("d3", vendor_address="2 Old Street"),
            doc("d2", gstin="", vendor_address="3 Other Street"), doc("d1", gstin="", vendor_address="3 Other Street")]
    current = {"gstin": GSTIN, "vendor_name": "Acme Traders", "vendor_phone": ACME["vendor_phone"]}
    assert lookup(docs, current, "vendor_address") is None


def test_name_rule_docs_with_conflicting_gstins_do_not_fill():
    # the current GSTIN is unknown; two earlier documents agree on name and phone but are two companies
    docs = [doc("d2", gstin=GSTIN), doc("d1", gstin=OTHER_GSTIN)]
    current = {"vendor_name": "Acme Traders", "vendor_phone": ACME["vendor_phone"], "gstin": None}
    assert lookup(docs, current, "vendor_email") is None
    same = [doc("d2", gstin=GSTIN), doc("d1", gstin=GSTIN)]
    assert lookup(same, current, "vendor_email").value == ACME["vendor_email"]
    one_unknown = [doc("d2", gstin=GSTIN), HistoryDoc("d1", {k: v for k, v in ACME.items() if k != "gstin"})]
    assert lookup(one_unknown, current, "vendor_email").value == ACME["vendor_email"]
