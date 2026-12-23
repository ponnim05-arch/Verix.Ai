"""The optional PaddleOCR service (ocr_service/): the line-to-word adapter and the HTTP contract, with a fake engine
(paddle itself is never imported here)."""

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from ocr_service import server
from ocr_service.words import lines_to_words

TOKEN = "t" * 24


def _png(width=300, height=200) -> bytes:
    ok, buf = cv2.imencode(".png", np.full((height, width, 3), 255, np.uint8))
    assert ok
    return buf.tobytes()


class FakeEngine:
    def __init__(self, lines=None, fail=False):
        self.lines, self.fail, self.seen = lines or [], fail, []

    def __call__(self, image):
        self.seen.append(image.shape[:2])
        if self.fail:
            raise RuntimeError("boom /secret/path")
        return list(self.lines)


def _client(engine=None, token=TOKEN):
    return TestClient(server.create_app(engine=engine or FakeEngine(), token=token))


def _post(client, body, token=TOKEN, **headers):
    return client.post("/ocr", content=body, headers={"authorization": f"Bearer {token}", **headers})


# --- lines to words ------------------------------------------------------------------------------------------------------

def test_a_line_is_split_into_words_sharing_its_box_by_character_count():
    words = lines_to_words([("Total Amount : 32,250.4", 0.97, (100, 50, 300, 70))], 1.0, 800, 600)
    assert [w["text"] for w in words] == ["Total", "Amount", ":", "32,250.4"]
    assert words[0]["bbox"][0] == 100 and words[-1]["bbox"][2] == 300
    assert all(a["bbox"][2] <= b["bbox"][0] for a, b in zip(words, words[1:]))
    assert {w["conf"] for w in words} == {0.97}


def test_boxes_are_scaled_back_to_the_original_page_and_clipped():
    assert lines_to_words([("Date", 1.0, (100, 100, 300, 130))], 0.5, 1000, 400)[0]["bbox"] == [200, 200, 600, 260]
    assert lines_to_words([("Date", 1.0, (400, 100, 600, 130))], 0.5, 1000, 400)[0]["bbox"] == [800, 200, 1000, 260]


@pytest.mark.parametrize("line", [("   ", 1.0, (0, 0, 10, 10)), ("x", 1.0, (5, 5, 5, 20)), ("x", 1.0, (900, 5, 950, 20))])
def test_empty_or_degenerate_lines_give_no_words(line):
    assert lines_to_words([line], 1.0, 800, 600) == []


def test_confidence_is_clamped_to_zero_one():
    assert lines_to_words([("a", 7.0, (0, 0, 10, 10)), ("b", -2, (0, 20, 10, 30))], 1.0, 100, 100)[0]["conf"] == 1.0


# --- the HTTP contract ---------------------------------------------------------------------------------------------------

def test_a_valid_image_returns_its_words_and_size():
    client = _client(FakeEngine([("Invoice No: INV-1", 0.9, (10, 10, 200, 30))]))
    response = _post(client, _png())
    assert response.status_code == 200
    body = response.json()
    assert body["width"] == 300 and body["height"] == 200
    assert [w["text"] for w in body["words"]] == ["Invoice", "No:", "INV-1"]


def test_a_large_page_is_shrunk_before_the_engine_sees_it():
    engine = FakeEngine()
    assert _post(_client(engine), _png(3000, 2000)).status_code == 200
    assert max(engine.seen[0]) == server.CAP_SIDE


@pytest.mark.parametrize("header", [{}, {"authorization": "Bearer wrong" + "x" * 20}, {"authorization": "Basic abc"}])
def test_requests_without_the_secret_are_refused(header):
    client = _client()
    response = client.post("/ocr", content=_png(), headers=header)
    assert response.status_code == 401 and response.json() == {"error": "Unauthorized."}


def test_garbage_empty_and_oversized_bodies_are_refused_with_fixed_messages():
    client = _client()
    assert _post(client, b"not an image").json() == {"error": "The image could not be read."}
    assert _post(client, b"").status_code == 400
    big = _post(client, b"x", **{"content-length": str(server.MAX_BYTES + 1)})
    assert big.status_code == 413


def test_an_engine_failure_does_not_leak_details():
    response = _post(_client(FakeEngine(fail=True)), _png())
    assert response.status_code == 500 and "secret" not in response.text and "boom" not in response.text


def test_the_service_refuses_to_start_without_a_real_secret():
    with pytest.raises(RuntimeError):
        server.create_app(engine=FakeEngine(), token="short")


def test_health_needs_no_secret_and_docs_are_off():
    client = _client()
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def _slot(client):
    """The service's one-read-at-a-time lock."""
    import threading

    return next(c.cell_contents for f in client.app.routes if getattr(f, "path", "") == "/ocr"
                for c in (f.endpoint.__closure__ or ()) if isinstance(c.cell_contents, type(threading.Lock())))


def test_a_second_read_waits_for_the_running_one_instead_of_being_refused():
    import threading

    client = _client()
    lock = _slot(client)
    lock.acquire()
    threading.Timer(0.4, lock.release).start()  # the running read finishes shortly
    assert _post(client, _png()).status_code == 200


def test_a_read_that_cannot_get_its_turn_in_time_gets_busy(monkeypatch):
    monkeypatch.setattr(server, "BUSY_WAIT_SECONDS", 0.2)
    client = _client()
    lock = _slot(client)
    lock.acquire()
    try:
        assert _post(client, _png()).status_code == 429
    finally:
        lock.release()


# --- the two engines -----------------------------------------------------------------------------------------------------

def _fake_rapidocr(monkeypatch, output):
    """Stands in for the `rapidocr` package (not installed for the backend's tests)."""
    import sys
    import types

    module = types.ModuleType("rapidocr")
    module.RapidOCR = lambda params=None: lambda image: output
    monkeypatch.setitem(sys.modules, "rapidocr", module)


def test_rapid_engine_turns_four_corner_boxes_into_upright_ones(monkeypatch):
    from types import SimpleNamespace

    from ocr_service import engine

    tilted = np.array([[[10, 22], [110, 20], [111, 40], [11, 42]]], dtype=np.float32)
    _fake_rapidocr(monkeypatch, SimpleNamespace(boxes=tilted, txts=("Invoice No",), scores=(0.9,)))
    assert list(engine.RapidEngine()(np.zeros((100, 200, 3), np.uint8))) == [("Invoice No", 0.9, (10, 20, 111, 42))]


def test_rapid_engine_gives_nothing_for_a_blank_page(monkeypatch):
    from types import SimpleNamespace

    from ocr_service import engine

    _fake_rapidocr(monkeypatch, SimpleNamespace(boxes=None, txts=None, scores=None))
    assert list(engine.RapidEngine()(np.zeros((100, 200, 3), np.uint8))) == []


@pytest.mark.parametrize("name, expected", [(None, "PaddleEngine"), ("paddle", "PaddleEngine"), ("rapid", "RapidEngine")])
def test_the_engine_is_chosen_by_ocr_engine(monkeypatch, name, expected):
    from ocr_service import engine

    for cls in ("PaddleEngine", "RapidEngine"):
        monkeypatch.setattr(engine, cls, lambda cls=cls: cls)
    monkeypatch.delenv("OCR_ENGINE", raising=False)
    if name:
        monkeypatch.setenv("OCR_ENGINE", name)
    assert engine.load_engine() == expected


def test_an_unknown_engine_name_stops_the_service(monkeypatch):
    from ocr_service import engine

    monkeypatch.setenv("OCR_ENGINE", "rapdi")
    with pytest.raises(RuntimeError):
        engine.load_engine()


def test_the_real_rapidocr_reads_a_word_where_it_is_on_a_large_page():
    """Catches a change in RapidOCR's settings or output; runs only where it is installed."""
    pytest.importorskip("rapidocr")
    from ocr_service import engine

    page = np.full((2000, 1600, 3), 255, np.uint8)
    cv2.putText(page, "INVOICE 4821", (800, 1500), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (0, 0, 0), 5)
    lines = list(engine.RapidEngine()(page))
    assert "4821" in "".join(text for text, _, _ in lines)
    x0, y0, x1, y1 = lines[0][2]  # in the page's own coordinates, although it was read shrunk
    assert 750 < x0 < 850 and 1400 < y0 < 1500 and x1 > 1150 and y1 < 1550
