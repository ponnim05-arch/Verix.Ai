"""The optional second OCR engine over HTTP (app.remote_ocr): configuration, the client and the merge rules."""

import json
from datetime import date

import httpx
import numpy as np
import pytest

from app.extract import Candidate
from app.ocr import Word
from app.remote_ocr import RemoteConfig, config_from_env, merge_candidates, remote_words

TOKEN = "s" * 24
IMAGE = np.full((200, 300, 3), 255, np.uint8)
TODAY = date(2026, 6, 30)


# --- configuration ---------------------------------------------------------------------------------------------------------

def _env(url, token=TOKEN, timeout=None):
    env = {"VERIX_OCR_SERVICE_URL": url, "VERIX_OCR_SERVICE_TOKEN": token}
    if timeout is not None:
        env["VERIX_OCR_SERVICE_TIMEOUT"] = timeout
    return env


def test_it_is_off_unless_both_the_url_and_the_secret_are_set():
    assert config_from_env({}) is None
    assert config_from_env({"VERIX_OCR_SERVICE_URL": "https://ocr.example.com"}) is None
    assert config_from_env({"VERIX_OCR_SERVICE_TOKEN": TOKEN}) is None
    assert config_from_env(_env("https://ocr.example.com", token="")) is None


@pytest.mark.parametrize("url", [
    "http://ocr.example.com", "ftp://ocr.example.com", "https://user:pw@ocr.example.com", "https://", "ocr.example.com", "",
    "https://ocr.example.com/?x=1#f", "http://10.0.0.5:7860", "http://192.168.1.20:7860",
])
def test_unsafe_or_malformed_addresses_switch_it_off(url):
    assert config_from_env(_env(url)) is None


@pytest.mark.parametrize("url", [
    "https://ocr.example.com", "https://ocr.example.com/", "http://localhost:7860", "http://127.0.0.1:7860",
    "http://ocr:7860", "http://verix-ocr:7860",  # a container-network name (docker compose): one label, never a public host
])
def test_https_and_local_http_addresses_are_accepted(url):
    config = config_from_env(_env(url))
    assert config is not None and config.token == TOKEN and not config.url.endswith("/")


@pytest.mark.parametrize("raw, expected", [(None, 30.0), ("12", 12.0), ("0", 30.0), ("9999", 30.0), ("x", 30.0), ("0.5", 30.0)])
def test_the_timeout_is_bounded(raw, expected):
    assert config_from_env(_env("https://ocr.example.com", timeout=raw)).timeout == expected


# --- the client ------------------------------------------------------------------------------------------------------------

CONFIG = RemoteConfig(url="https://ocr.example.com", token=TOKEN, timeout=5.0)


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok(words):
    return lambda request: httpx.Response(200, json={"width": 300, "height": 200, "words": words})


def test_words_come_back_as_ocr_words_and_the_secret_is_sent_as_a_bearer_token():
    seen = {}

    def handler(request):
        seen["auth"], seen["body"], seen["url"] = request.headers["authorization"], request.content, str(request.url)
        return httpx.Response(200, json={"width": 300, "height": 200, "words": [{"text": "Total", "conf": 0.9, "bbox": [10, 10, 60, 30]}]})

    words = remote_words(IMAGE, CONFIG, client=_client(handler))
    assert words == [Word("Total", 0.9, (10, 10, 60, 30))]
    assert seen["auth"] == f"Bearer {TOKEN}" and seen["url"] == "https://ocr.example.com/ocr"
    assert seen["body"][:4] == b"\x89PNG"


def test_a_page_with_no_words_is_an_empty_list_not_a_failure():
    assert remote_words(IMAGE, CONFIG, client=_client(_ok([]))) == []


@pytest.mark.parametrize("response", [
    httpx.Response(401, json={"error": "Unauthorized."}), httpx.Response(500, text="boom"), httpx.Response(200, text="not json"),
    httpx.Response(200, json=["words"]), httpx.Response(200, json={"words": "x"}), httpx.Response(200, json={}),
])
def test_any_failure_gives_none_so_the_built_in_ocr_carries_on(response):
    assert remote_words(IMAGE, CONFIG, client=_client(lambda request: response)) is None


def test_a_timeout_or_connection_error_gives_none():
    def boom(request):
        raise httpx.ConnectTimeout("slow")

    assert remote_words(IMAGE, CONFIG, client=_client(boom)) is None


def test_malformed_words_are_dropped_and_boxes_clipped_to_the_page():
    bad = [
        {"text": "ok", "conf": 0.5, "bbox": [-20, 5, 400, 40]},          # clipped to the page
        {"text": "", "conf": 0.5, "bbox": [1, 1, 5, 5]},                   # empty
        {"text": "x" * 500, "conf": 0.5, "bbox": [1, 1, 5, 5]},            # too long
        {"text": "nan", "conf": float("nan"), "bbox": [1, 1, 5, 5]} if False else {"text": "n", "conf": "high", "bbox": [1, 1, 5, 5]},
        {"text": "flat", "conf": 0.5, "bbox": [50, 5, 50, 40]},            # no width
        {"text": "ctl\x00", "conf": 0.5, "bbox": [1, 1, 5, 5]},            # control character
        {"text": "short", "conf": 0.5, "bbox": [1, 2, 3]},                 # wrong box
    ]
    words = remote_words(IMAGE, CONFIG, client=_client(_ok(bad)))
    assert words == [Word("ok", 0.5, (0, 5, 300, 40))]


def test_too_many_words_is_a_failure_not_a_flood():
    many = [{"text": "a", "conf": 0.5, "bbox": [1, 1, 5, 5]}] * 6000
    assert remote_words(IMAGE, CONFIG, client=_client(_ok(many))) is None


# --- the merge -------------------------------------------------------------------------------------------------------------

def _c(field, text, conf=0.8, bbox=(0, 0, 10, 10)):
    return Candidate(field, text, conf, bbox)


def test_an_amount_the_remote_engine_read_cleanly_replaces_a_garbled_local_reading():
    merged, agreed = merge_candidates({"tax": _c("tax", "€5,2704", 0.1)}, {"tax": _c("tax", "5,270.4", 1.0)}, TODAY)
    assert merged["tax"].text == "5,270.4" and agreed == set()


def test_an_unusable_remote_amount_never_replaces_a_usable_local_one():
    merged, _ = merge_candidates({"total": _c("total", "32,250.4")}, {"total": _c("total", "3x,2o0")}, TODAY)
    assert merged["total"].text == "32,250.4"


def test_the_remote_date_wins_only_when_it_is_a_real_date():
    good, _ = merge_candidates({"date": _c("date", "12-May-2022")}, {"date": _c("date", "12-May-2021", 1.0)}, TODAY)
    assert good["date"].text == "12-May-2021"
    bad, _ = merge_candidates({"date": _c("date", "12-May-2021")}, {"date": _c("date", "32-Foo-2021", 1.0)}, TODAY)
    assert bad["date"].text == "12-May-2021"


def test_two_engines_reading_the_same_text_count_as_agreement_and_lift_confidence_to_the_accept_level():
    merged, agreed = merge_candidates({"customer_name": _c("customer_name", "Rakesh Enterprises", 0.78)},
                                      {"customer_name": _c("customer_name", "rakesh  enterprises", 1.0)}, TODAY)
    assert agreed == {"customer_name"}
    assert merged["customer_name"].text == "Rakesh Enterprises" and merged["customer_name"].conf >= 0.85


def test_two_engines_that_disagree_on_a_text_field_cap_the_confidence_below_the_accept_level():
    merged, agreed = merge_candidates({"vendor_name": _c("vendor_name", "Acme Traders", 0.95)},
                                      {"vendor_name": _c("vendor_name", "Acne Traders", 1.0)}, TODAY)
    assert agreed == set() and merged["vendor_name"].text == "Acme Traders" and merged["vendor_name"].conf < 0.85


def test_one_reading_containing_the_other_is_neither_agreement_nor_conflict():
    merged, agreed = merge_candidates({"vendor_name": _c("vendor_name", "Zetran Corporation", 0.94)},
                                      {"vendor_name": _c("vendor_name", "zetran Zetran Corporation", 1.0)}, TODAY)
    assert agreed == set() and merged["vendor_name"].text == "Zetran Corporation" and merged["vendor_name"].conf == 0.94


def test_a_text_field_only_the_remote_engine_found_is_kept_but_never_trusted_on_its_own():
    merged, agreed = merge_candidates({}, {"invoice_number": _c("invoice_number", "INV-000125", 1.0)}, TODAY)
    assert merged["invoice_number"].text == "INV-000125" and merged["invoice_number"].conf < 0.85 and agreed == set()


def test_a_field_only_the_local_engine_found_is_unchanged():
    local = {"vendor_name": _c("vendor_name", "Acme", 0.9)}
    assert merge_candidates(local, {}, TODAY) == (local, set())


def test_a_remote_gstin_wins_only_with_a_valid_layout():
    merged, _ = merge_candidates({"gstin": _c("gstin", "29ABCDE1234F1Z5x")}, {"gstin": _c("gstin", "29ABCDE1234F1Z5", 1.0)}, TODAY)
    assert merged["gstin"].text == "29ABCDE1234F1Z5"
    merged, _ = merge_candidates({"gstin": _c("gstin", "123456789321456")}, {"gstin": _c("gstin", "123456789321450", 1.0)}, TODAY)
    assert merged["gstin"].text == "123456789321456"


# --- the pipeline with the second engine ------------------------------------------------------------------------------------
from pathlib import Path  # noqa: E402

from app import pipeline  # noqa: E402
from app.loader import LoadedPage  # noqa: E402
from app import remote_ocr  # noqa: E402
from app.remote_ocr import RemoteConfig


def _line(y, *cells, conf=0.9):
    out, x = [], 10
    for text in cells:
        out.append(Word(text, conf, (x, y, x + 9 * len(text), y + 14)))
        x += 9 * len(text) + 9
    return out


PAGE = LoadedPage(image=np.full((400, 600, 3), 255, np.uint8), page_count=1)


def _read(monkeypatch, local, remote, *, configured=True):
    monkeypatch.setattr(pipeline, "_safe_ocr", lambda image, warnings: local)
    monkeypatch.setattr(pipeline, "_fill_missing", lambda image, words, candidates: words)
    monkeypatch.setattr(pipeline, "config_from_env", lambda env: RemoteConfig("https://ocr.example.com", TOKEN, 5.0) if configured else None)
    calls = []

    def fake(image, config):
        calls.append(config)
        return remote

    monkeypatch.setattr(pipeline, "remote_words", fake)
    result = pipeline._initial_read(Path("x.png"), PAGE, TODAY)[0]
    return {f.field: f for f in result.fields}, result, calls


def test_nothing_is_sent_anywhere_when_the_service_is_not_configured(monkeypatch):
    _, _, calls = _read(monkeypatch, _line(10, "Customer", "Acme", "Traders", conf=0.9), [], configured=False)
    assert calls == []


def test_two_engines_reading_the_same_customer_verify_it_where_one_weak_reading_would_not(monkeypatch):
    local, remote = _line(10, "Customer", "Rakesh", "Enterprises", conf=0.7), _line(10, "Customer", "Rakesh", "Enterprises", conf=1.0)
    alone, _, _ = _read(monkeypatch, local, None)
    assert alone["customer_name"].status.value == "not_recoverable"
    both, _, _ = _read(monkeypatch, local, remote)
    record = both["customer_name"]
    assert record.status.value == "verified" and record.final_value == "Rakesh Enterprises"
    assert any("two independent OCR engines" in n for n in record.checks_passed)


def test_two_engines_that_disagree_never_verify_a_text_field(monkeypatch):
    local, remote = _line(10, "Customer", "Acme", "Traders", conf=0.95), _line(10, "Customer", "Acne", "Traders", conf=1.0)
    fields, _, _ = _read(monkeypatch, local, remote)
    assert fields["customer_name"].status.value == "not_recoverable"


def test_a_clean_remote_amount_lets_the_totals_check_pass_where_the_local_one_was_garbled(monkeypatch):
    local = _line(10, "Subtotal", "1,000.00") + _line(40, "Tax", "18O.0O") + _line(70, "Total", "1,180.00")
    remote = _line(10, "Subtotal", "1,000.00") + _line(40, "Tax", "180.00") + _line(70, "Total", "1,180.00")
    before, _, _ = _read(monkeypatch, local, None)
    assert before["tax"].status.value == "not_recoverable"
    after, _, _ = _read(monkeypatch, local, remote)
    assert [after[f].status.value for f in ("subtotal", "tax", "total")] == ["verified"] * 3
    assert after["tax"].final_value == "180.00"


def test_a_service_that_does_not_answer_leaves_the_result_as_it_was_with_a_plain_warning(monkeypatch):
    local = _line(10, "Subtotal", "1,000.00") + _line(40, "Tax", "180.00") + _line(70, "Total", "1,180.00")
    base, _, _ = _read(monkeypatch, local, [], configured=True)
    down, result, calls = _read(monkeypatch, local, None)
    assert len(calls) == 1 and pipeline.REMOTE_FAILED_WARNING in result.warnings
    assert {k: v.final_value for k, v in down.items()} == {k: v.final_value for k, v in base.items()}


# --- a name the blurry first read disagrees on: a sharpened pass may side with the second engine, letter for letter -----
def _read_enhanced(monkeypatch, local, remote, enhanced):
    passes = []

    def fake(image, index):
        passes.append(index)
        return enhanced[index] if index < len(enhanced) else []

    monkeypatch.setattr(pipeline, "ocr_page_enhanced", fake)
    fields, _, _ = _read(monkeypatch, local, remote)
    return fields["customer_name"], passes


def _customer(*name, conf=0.5):
    return _line(10, "Customer", *name, conf=conf)


def test_a_sharpened_pass_that_matches_the_second_engine_verifies_the_name(monkeypatch):
    record, passes = _read_enhanced(
        monkeypatch, _customer("Retesh", "Exterprses", conf=0.4), _customer("Rakesh", "Enterprises", conf=1.0),
        [_customer("Rakesh", "Enterprses", conf=0.7), _customer("Rakesh", "Enterprises", conf=0.6)],
    )
    assert (record.status.value, record.final_value) == ("verified", "Rakesh Enterprises")
    assert any("two independent OCR engines" in n for n in record.checks_passed)
    assert passes == [0, 1]  # stops as soon as the two engines agree


def test_a_name_no_pass_confirms_stays_unaccepted(monkeypatch):
    record, passes = _read_enhanced(
        monkeypatch, _customer("Retesh", "Exterprses"), _customer("Mukesh", "Enterprises", conf=1.0),
        [_customer("Rakesh", "Enterprises"), _customer("Rakesh", "Enterprises"), _customer("Rakesh", "Enterprses")],
    )
    assert record.status.value == "not_recoverable"
    assert passes == [0, 1, 2, 3]  # every pass tried, none accepted


def test_no_extra_reading_when_the_engines_already_agree(monkeypatch):
    record, passes = _read_enhanced(
        monkeypatch, _customer("Rakesh", "Enterprises", conf=0.7), _customer("Rakesh", "Enterprises", conf=1.0), [],
    )
    assert record.status.value == "verified" and passes == []


# --- a service on a free host sleeps: wait for it to wake, within the timeout, and nudge it early ----------------------
PATIENT = RemoteConfig(CONFIG.url, CONFIG.token, 30.0)  # the default timeout


def _sequence(*replies):
    calls = []

    def handler(request):
        calls.append(request)
        reply = replies[min(len(calls), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply

    return calls, _client(handler)


@pytest.fixture
def naps(monkeypatch):
    slept = []
    monkeypatch.setattr(remote_ocr, "_sleep", slept.append)
    return slept


@pytest.mark.parametrize("starting", [httpx.Response(502), httpx.Response(503), httpx.Response(504), httpx.ConnectError("refused")])
def test_a_service_that_is_still_starting_is_asked_again(starting, naps):
    calls, client = _sequence(starting, starting, httpx.Response(200, json={"words": [{"text": "A", "conf": 1.0, "bbox": [1, 1, 9, 9]}]}))
    words = remote_words(IMAGE, PATIENT, client=client)
    assert [w.text for w in words] == ["A"] and len(calls) == 3 and len(naps) == 2


@pytest.mark.parametrize("final", [httpx.Response(401), httpx.Response(500), httpx.ReadTimeout("slow")])
def test_a_real_failure_is_not_retried(final, naps):
    calls, client = _sequence(final)
    assert remote_words(IMAGE, PATIENT, client=client) is None and len(calls) == 1 and naps == []


def test_the_retries_stay_within_the_timeout(naps):
    calls, client = _sequence(httpx.Response(503))
    assert remote_words(IMAGE, RemoteConfig(CONFIG.url, CONFIG.token, 12.0), client=client) is None
    assert sum(naps) < 12.0 and len(calls) == len(naps) + 1


def test_waking_asks_the_health_route_without_the_secret_and_never_raises(monkeypatch):
    seen = []

    def get(url, **kwargs):
        seen.append((url, kwargs.get("headers")))
        raise httpx.ConnectError("asleep")

    monkeypatch.setattr(remote_ocr.httpx, "get", get)
    remote_ocr.wake(CONFIG).join(5)
    assert seen == [("https://ocr.example.com/health", None)]
