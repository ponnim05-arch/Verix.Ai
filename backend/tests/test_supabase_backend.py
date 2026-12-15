"""SupabaseBackend against hand-written stub clients: no network, no real key."""

import httpx
import pytest
from postgrest.exceptions import APIError
from storage3.exceptions import StorageApiError

import app.supabase_backend as sb
from app.db import Store, StorageUnavailable
from app.supabase_backend import StorageNotConfigured, SupabaseBackend, make_store

KEY = "SECRET-KEY-123"
URL = "https://x.supabase.co"


class StubResponse:
    def __init__(self, data):
        self.data = data


class StubQuery:
    def __init__(self, client, table):
        self.client = client
        self.table = table
        self.calls = []

    def _record(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        return self

    def insert(self, row):
        return self._record("insert", row)

    def select(self, columns):
        return self._record("select", columns)

    def eq(self, column, value):
        return self._record("eq", column, value)

    def limit(self, n):
        return self._record("limit", n)

    def order(self, column, desc=False):
        return self._record("order", column, desc=desc)

    def range(self, start, end):
        return self._record("range", start, end)

    def execute(self):
        self.client.queries.append(self)
        if self.client.raises:
            raise self.client.raises
        if self.client.raise_on_query == len(self.client.queries):
            raise self.client.raise_on_query_error
        data = self.client.table_data
        for name, args, _ in self.calls:
            if name == "range":  # inclusive on both ends, like PostgREST
                data = data[args[0] : args[1] + 1]
        return StubResponse(data)


class StubBucket:
    def __init__(self, client, name):
        self.client = client
        self.name = name

    def _act(self, op, *args):
        self.client.storage_calls.append((self.name, op, *args))
        if self.client.raises:
            raise self.client.raises

    def upload(self, path, file, file_options=None):
        self._act("upload", path, file, file_options)

    def download(self, path):
        self._act("download", path)
        return self.client.download_bytes

    def remove(self, paths):
        self._act("remove", paths)


class StubStorage:
    def __init__(self, client):
        self.client = client

    def from_(self, name):
        return StubBucket(self.client, name)


class StubClient:
    def __init__(self):
        self.raises = None
        self.raise_on_query = None
        self.raise_on_query_error = None
        self.table_data = []
        self.download_bytes = b""
        self.queries = []
        self.storage_calls = []
        self.storage = StubStorage(self)

    def table(self, name):
        return StubQuery(self, name)


ID = "a" * 32


@pytest.fixture
def client():
    return StubClient()


@pytest.fixture
def backend(client):
    return SupabaseBackend(client)


def test_put_image_uploads_png_to_bucket_with_content_type(backend, client):
    backend.put_image(ID, b"png-bytes")
    assert client.storage_calls == [
        ("verix-documents", "upload", f"{ID}.png", b"png-bytes", {"content-type": "image/png"})
    ]


def test_get_image_downloads_object_from_bucket(backend, client):
    client.download_bytes = b"png-bytes"
    assert backend.get_image(ID) == b"png-bytes"
    assert client.storage_calls == [("verix-documents", "download", f"{ID}.png")]


def test_delete_image_removes_object_from_bucket(backend, client):
    backend.delete_image(ID)
    assert client.storage_calls == [("verix-documents", "remove", [f"{ID}.png"])]


def test_insert_document_writes_to_verix_documents_table(backend, client):
    row = {
        "id": ID,
        "filename": "a.pdf",
        "result": {"k": 1},
        "verified": 3,
        "recovered": 1,
        "needs_review": 2,
    }
    backend.insert_document(row)
    (query,) = client.queries
    assert query.table == "verix_documents"
    assert query.calls == [("insert", (row,), {})]


def test_get_document_returns_result_dict_or_none(backend, client):
    client.table_data = [{"result": {"id": ID, "fields": []}}]
    assert backend.get_document(ID) == {"id": ID, "fields": []}
    query = client.queries[0]
    assert query.table == "verix_documents"
    assert ("select", ("result",), {}) in query.calls
    assert ("eq", ("id", ID), {}) in query.calls
    assert ("limit", (1,), {}) in query.calls

    client.table_data = []
    assert backend.get_document(ID) is None


def _summary(n):
    return {"id": f"{n:032x}", "filename": f"{n}.pdf", "verified": n, "recovered": 0, "needs_review": 0}


def test_list_documents_orders_newest_first_and_selects_summary_columns(backend, client):
    rows = [_summary(2), _summary(1)]
    client.table_data = rows
    assert backend.list_documents() == rows
    query = client.queries[0]
    assert query.table == "verix_documents"
    assert ("select", ("id,filename,verified,recovered,needs_review",), {}) in query.calls
    orders = [c for c in query.calls if c[0] == "order"]
    assert orders == [
        ("order", ("created_at",), {"desc": True}),
        ("order", ("id",), {"desc": True}),
    ]


def test_list_documents_pages_through_more_than_one_thousand_rows(backend, client):
    rows = [_summary(n) for n in range(2500)]
    client.table_data = rows
    assert backend.list_documents() == rows
    ranges = [c[1] for q in client.queries for c in q.calls if c[0] == "range"]
    assert ranges == [(0, 999), (1000, 1999), (2000, 2999)]
    assert sb.PAGE_SIZE == 1000


def test_list_documents_of_exactly_one_page_asks_for_a_second_empty_page(backend, client):
    rows = [_summary(n) for n in range(1000)]
    client.table_data = rows
    assert backend.list_documents() == rows
    ranges = [c[1] for q in client.queries for c in q.calls if c[0] == "range"]
    assert ranges == [(0, 999), (1000, 1999)]


def test_list_documents_with_no_rows_is_an_empty_list(backend, client):
    client.table_data = []
    assert backend.list_documents() == []
    assert len(client.queries) == 1


def test_list_documents_failure_on_a_later_page_is_translated(backend, client):
    client.table_data = [_summary(n) for n in range(2500)]
    client.raise_on_query = 2
    client.raise_on_query_error = Exception(f"{URL} {KEY}")
    with pytest.raises(StorageUnavailable) as exc:
        backend.list_documents()
    assert KEY not in str(exc.value) and URL not in str(exc.value)
    assert exc.value.__suppress_context__ is True


@pytest.mark.parametrize(
    "error",
    [
        StorageApiError("Object not found", "not_found", 404),
        StorageApiError("Not found", "NoSuchKey", 400),
        StorageApiError("gone", "whatever", "404"),
    ],
)
def test_download_of_missing_object_returns_none(backend, client, error):
    client.raises = error
    assert backend.get_image(ID) is None


def _api_error():
    return APIError({"message": "boom", "code": "500", "hint": None, "details": None})


FAILURES = [
    _api_error(),
    StorageApiError("server error", "internal", 500),
    httpx.ConnectError("refused"),
    OSError("socket closed"),
]

CALLS = [
    lambda b: b.put_image(ID, b"x"),
    lambda b: b.get_image(ID),
    lambda b: b.delete_image(ID),
    lambda b: b.insert_document({"id": ID}),
    lambda b: b.get_document(ID),
    lambda b: b.list_documents(),
]


@pytest.mark.parametrize("error", FAILURES, ids=lambda e: type(e).__name__)
@pytest.mark.parametrize("call", CALLS, ids=range(len(CALLS)))
def test_other_failures_become_storage_unavailable(backend, client, call, error):
    client.raises = error
    with pytest.raises(StorageUnavailable) as exc:
        call(backend)
    assert exc.value.__cause__ is None
    assert exc.value.__suppress_context__ is True


def test_storage_unavailable_message_never_contains_the_key_or_url(backend, client):
    for error in (
        httpx.ConnectError(f"failed calling {URL} with {KEY}"),
        StorageApiError(f"{URL} {KEY}", KEY, 500),
        APIError({"message": f"{URL} {KEY}", "code": KEY, "hint": KEY, "details": URL}),
    ):
        client.raises = error
        for call in CALLS:
            with pytest.raises(StorageUnavailable) as exc:
                call(backend)
            assert KEY not in str(exc.value)
            assert URL not in str(exc.value)
            assert exc.value.__cause__ is None
            assert exc.value.__suppress_context__ is True


def test_unexpected_exception_text_is_not_leaked_either(backend, client):
    client.raises = Exception(f"failed calling {URL} with {KEY}")
    with pytest.raises(StorageUnavailable) as exc:
        backend.get_document(ID)
    assert KEY not in str(exc.value)
    assert URL not in str(exc.value)
    assert exc.value.__suppress_context__ is True


def test_store_save_with_failing_insert_deletes_the_uploaded_image(client):
    # End to end through Store: the failed row insert removes the image from the bucket.
    from app.schema import DocumentResult

    result = DocumentResult(id=ID, filename="a.pdf", fields=[], rule_results=[])
    backend = SupabaseBackend(client)
    original = client.table

    def failing_table(name):
        client.raises = _api_error()
        return original(name)

    client.table = failing_table
    with pytest.raises(StorageUnavailable):
        Store(backend).save(result, b"png")
    ops = [c[1] for c in client.storage_calls]
    assert ops == ["upload", "remove"]


# ---- make_store -----------------------------------------------------------------------


@pytest.fixture
def created(monkeypatch):
    class Calls(list):
        options: list = []

    calls = Calls()
    calls.options = []

    def fake_create_client(url, key, *a, **kw):
        calls.append((url, key))
        calls.options.append(kw.get("options"))
        return StubClient()

    monkeypatch.setattr(sb, "create_client", fake_create_client)
    return calls


def test_make_store_builds_a_store_from_stripped_variables(created):
    store = make_store({"SUPABASE_URL": f"  {URL}\n", "SUPABASE_SERVICE_KEY": f" {KEY} "})
    assert isinstance(store, Store)
    assert isinstance(store.backend, SupabaseBackend)
    assert created == [(URL, KEY)]


def test_make_store_passes_explicit_ten_second_timeouts(created):
    make_store({"SUPABASE_URL": URL, "SUPABASE_SERVICE_KEY": KEY})
    (options,) = created.options
    assert options is not None
    assert options.postgrest_client_timeout == 10
    assert options.storage_client_timeout == 10
    assert sb.POSTGREST_TIMEOUT_SECONDS == 10
    assert sb.STORAGE_TIMEOUT_SECONDS == 10


@pytest.mark.parametrize("bad", [None, "", "   ", "\t\n"], ids=["missing", "empty", "spaces", "tabs"])
@pytest.mark.parametrize("name", ["SUPABASE_URL", "SUPABASE_SERVICE_KEY"])
def test_make_store_requires_both_variables(created, name, bad):
    env = {"SUPABASE_URL": URL, "SUPABASE_SERVICE_KEY": KEY}
    if bad is None:
        del env[name]
    else:
        env[name] = bad
    other = env["SUPABASE_SERVICE_KEY" if name == "SUPABASE_URL" else "SUPABASE_URL"]
    with pytest.raises(StorageNotConfigured) as exc:
        make_store(env)
    assert name in str(exc.value)
    assert other not in str(exc.value)
    assert created == []


def test_make_store_names_both_variables_when_both_missing(created):
    with pytest.raises(StorageNotConfigured) as exc:
        make_store({})
    assert "SUPABASE_URL" in str(exc.value)
    assert "SUPABASE_SERVICE_KEY" in str(exc.value)


@pytest.mark.parametrize("url", ["http://x.supabase.co", "x.supabase.co", "ftp://x.supabase.co", "https://"])
def test_make_store_rejects_non_https_url(created, url):
    with pytest.raises(StorageNotConfigured) as exc:
        make_store({"SUPABASE_URL": url, "SUPABASE_SERVICE_KEY": KEY})
    assert "SUPABASE_URL" in str(exc.value)
    assert KEY not in str(exc.value)
    if url != "https://":  # the message itself says "https://"
        assert url not in str(exc.value)
    assert created == []


def test_make_store_hides_values_when_the_client_library_rejects_them(monkeypatch):
    def boom(url, key, *a, **kw):
        raise ValueError(f"bad {url} {key}")

    monkeypatch.setattr(sb, "create_client", boom)
    with pytest.raises(StorageNotConfigured) as exc:
        make_store({"SUPABASE_URL": URL, "SUPABASE_SERVICE_KEY": KEY})
    assert KEY not in str(exc.value)
    assert URL not in str(exc.value)
    assert exc.value.__suppress_context__ is True


# ---- logging of translated failures -----------------------------------------------------

LOGGER = "verix.storage"


@pytest.mark.parametrize(
    "error",
    [_api_error(), StorageApiError("server error", "internal", 500), httpx.ConnectError("refused")],
    ids=lambda e: type(e).__name__,
)
def test_translated_failure_logs_operation_and_class_name(backend, client, caplog, error):
    client.raises = error
    with caplog.at_level("DEBUG", logger=LOGGER):
        with pytest.raises(StorageUnavailable):
            backend.get_document(ID)
    records = [r for r in caplog.records if r.name == LOGGER]
    assert len(records) == 1
    assert records[0].levelname == "ERROR"
    assert "get_document" in records[0].getMessage()
    assert type(error).__name__ in records[0].getMessage()


def test_logging_never_contains_the_message_url_or_key(backend, client, caplog):
    client.raises = Exception(f"{KEY} {URL}")
    with caplog.at_level("DEBUG"):
        for call in CALLS:
            with pytest.raises(StorageUnavailable):
                call(backend)
    records = [r for r in caplog.records if r.name == LOGGER]
    assert len(records) == len(CALLS)
    for record in records:
        assert "Exception" in record.getMessage()
        assert not record.exc_info
        assert not record.exc_text
        assert KEY not in repr(record.args) and URL not in repr(record.args)
        assert KEY not in record.getMessage() and URL not in record.getMessage()
    assert KEY not in caplog.text and URL not in caplog.text


def test_programming_error_is_still_translated_but_its_class_is_logged(backend, client, caplog):
    client.raises = TypeError(f"upload() got an unexpected argument {KEY}")
    with caplog.at_level("DEBUG", logger=LOGGER):
        with pytest.raises(StorageUnavailable):
            backend.put_image(ID, b"x")
    assert "put_image" in caplog.text and "TypeError" in caplog.text
    assert KEY not in caplog.text


def test_missing_object_and_success_log_nothing(backend, client, caplog):
    with caplog.at_level("DEBUG"):
        client.raises = StorageApiError("Object not found", "not_found", 404)
        assert backend.get_image(ID) is None
        client.raises = None
        client.download_bytes = b"png"
        backend.put_image(ID, b"png")
        assert backend.get_image(ID) == b"png"
        backend.delete_image(ID)
        backend.insert_document({"id": ID})
        client.table_data = []
        assert backend.get_document(ID) is None
        assert backend.list_documents() == []
    assert [r for r in caplog.records if r.name == LOGGER] == []
