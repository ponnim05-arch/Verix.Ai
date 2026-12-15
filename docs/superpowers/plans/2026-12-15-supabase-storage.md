# Supabase Storage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Store VERIX results in Postgres and page images in a private bucket on Supabase instead of SQLite and a local `pages` folder, with the HTTP API unchanged.

**Architecture:** `Store` (in `backend/app/db.py`) keeps its methods but delegates to a small `Backend` protocol. `SupabaseBackend` implements it with supabase-py; an in-memory `MemoryBackend` (tests only) keeps the 167 existing tests offline. `create_app` builds the real store from environment variables and turns any storage failure into a 503 with no key or URL in the text.

**Tech Stack:** Python 3.13, FastAPI, supabase-py 2.34 (`supabase`), pytest. Supabase project `smqpdxnccwiewvfbwzum` (ap-south-1).

**Spec:** `docs/superpowers/specs/2026-12-15-supabase-storage-design.md`

## Deviations from the approved spec (found while planning; both reported to the user)
- **Table lives in `public` as `verix_documents`, not in a `verix` schema.** The project's API exposes only default schemas and a new schema would be invisible to the Python client unless a project-wide setting is changed, which this session cannot do. Privacy is the same: Row-Level Security on, no policies, `anon` and `authenticated` revoked, only the service key can reach it.
- **Bucket is the existing private, empty `verix-documents` bucket**, not a new `pages` bucket. Objects are `<id>.png`.

## Global Constraints
- Use the existing active project "ponnim05-arch's Project" (ap-south-1). Do not touch "Resume-Analyser". Do not create a new project (cost).
- Backend-only access with a service key from `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` environment variables.
- Row-Level Security on with no public policies.
- No key is committed, logged, echoed or sent to the browser.
- A page image is never reachable by a public or signed link: the image route streams bytes from the server.
- Tests stay fast and offline; no test writes to the live project.
- Order of save: image first, then row; if the row fails, delete the image so nothing is orphaned.
- Errors from Supabase become a 503 "storage unavailable" with no key or URL in the text.
- The id pattern check (`^[0-9a-f]{32}$`) stays so an id can never form a path.
- The HTTP API (routes, status codes, response bodies) does not change, apart from the new 503.
- Do not modify the existing bucket's settings or any other table in the project.

## Review Focus
1. Supabase unreachable or erroring during upload → 503 and the uploaded temp file is gone (Task 3).
2. Row insert fails after the image uploaded → the image is deleted, nothing orphaned (Task 1).
3. `SUPABASE_URL` or `SUPABASE_SERVICE_KEY` missing, blank or whitespace, or URL not `https://` → startup error that names the variables, never prints their values (Task 2).
4. Unsafe or odd ids (`../x`, uppercase, 31 or 33 characters, URL-encoded slashes) → 404 and the backend is never called (Task 1).
5. An exception whose text contains the service key → key absent from the response body and from `str(StorageUnavailable)` (Tasks 2 and 3).
6. Row exists but its image is missing in the bucket → the document still loads and only the image route 404s (Task 1).

---

### Task 1: `Backend` protocol, `MemoryBackend`, and the new `Store`

**Files:**
- Modify: `backend/app/db.py` (replace SQLite body)
- Create: `backend/tests/memory_backend.py`
- Create: `backend/tests/test_store.py`

**Interfaces:**
- Produces, in `app/db.py`:
  - `class StorageUnavailable(Exception)`
  - `class Backend(Protocol)` with: `put_image(doc_id: str, png: bytes) -> None`, `get_image(doc_id: str) -> bytes | None`, `delete_image(doc_id: str) -> None`, `insert_document(row: dict) -> None`, `get_document(doc_id: str) -> dict | None` (returns the row's `result` dict), `list_documents() -> list[dict]` (newest first; keys `id, filename, verified, recovered, needs_review`).
  - `class Store`: `__init__(self, backend: Backend)`, `save(self, result: DocumentResult, page_png: bytes) -> None`, `get(self, doc_id: str) -> DocumentResult | None`, `image_bytes(self, doc_id: str) -> bytes | None`, `list(self) -> list[DocumentSummary]`.
  - `DocumentSummary` unchanged.
- Produces, in `tests/memory_backend.py`: `class MemoryBackend` implementing `Backend`, with public attributes `images: dict[str, bytes]` and `rows: list[dict]` so tests can inspect it. Insert row keys: `id, filename, result (dict), verified, recovered, needs_review`.

- [ ] **Step 1: Write failing tests in `backend/tests/test_store.py`** using a result built from the existing fixtures (`make_fixtures` + `process_document`, or a hand-built `DocumentResult` as other tests do). Tests, with assertions:
  - `test_save_then_get_round_trips`: `store.get(r.id) == r`.
  - `test_save_stores_counts_computed_from_field_statuses`: the inserted row's `verified/recovered/needs_review` equal the counts of `FieldStatus.VERIFIED / RECOVERED_VERIFIED / NEEDS_REVIEW`.
  - `test_list_is_newest_first_and_summaries_match`: save two results; `[s.id for s in store.list()] == [second.id, first.id]`.
  - `test_failed_row_insert_deletes_the_uploaded_image`: backend whose `insert_document` raises `StorageUnavailable`; `pytest.raises(StorageUnavailable)`; `backend.images == {}`.
  - `test_failed_image_upload_inserts_no_row`: `put_image` raises; `backend.rows == []`.
  - `@pytest.mark.parametrize("bad", ["../secret", "A"*32, "0"*31, "0"*33, "%2e%2e%2fx", ""])` `test_unsafe_ids_never_reach_the_backend`: `store.image_bytes(bad) is None` and `store.get(bad) is None` and the backend recorded no `get_image`/`get_document` call (give `MemoryBackend` a `calls: list[str]`).
  - `test_get_unknown_valid_id_is_none`: `store.get("0"*32) is None`.
  - `test_image_missing_but_row_present`: delete the image from `backend.images`; `store.get(id)` returns the result and `store.image_bytes(id) is None`.

- [ ] **Step 2: Run** `cd backend && python -m pytest tests/test_store.py -q` — expect FAIL (`MemoryBackend`/new `Store` not defined).

- [ ] **Step 3: Implement** `MemoryBackend` and the new `db.py`. `Store.save` order: `put_image`, then `insert_document`; if the insert raises, call `delete_image` (swallow a failure of the delete itself) and re-raise the original. `Store.get`/`image_bytes` return `None` for ids not matching `_ID` without calling the backend. Result goes into the row as `result.model_dump(mode="json")` and comes back through `DocumentResult.model_validate`. Remove all `sqlite3` code.

- [ ] **Step 4: Run** `python -m pytest tests/test_store.py -q` — expect all PASS.

- [ ] **Step 5: Commit** `git add backend/app/db.py backend/tests/memory_backend.py backend/tests/test_store.py && git commit -m "store delegates to a backend protocol; in-memory backend for tests"` (end the message with the attribution lines from the session).

---

### Task 2: `SupabaseBackend` and `make_store`

**Files:**
- Create: `backend/app/supabase_backend.py`
- Create: `backend/tests/test_supabase_backend.py`
- Modify: `backend/requirements.txt` (add `supabase`)

**Interfaces:**
- Consumes: `Backend`, `Store`, `StorageUnavailable` from `app.db`.
- Produces:
  - `class StorageNotConfigured(RuntimeError)`
  - `class SupabaseBackend` (implements `Backend`), `__init__(self, client)`; constants `TABLE = "verix_documents"`, `BUCKET = "verix-documents"`.
  - `make_store(env: Mapping[str, str]) -> Store`: reads `SUPABASE_URL` and `SUPABASE_SERVICE_KEY`; builds `supabase.create_client(url, key)` and returns `Store(SupabaseBackend(client))`.

- [ ] **Step 1: Write failing tests** in `test_supabase_backend.py` using a hand-written stub client object that records calls and can be told to raise (no network):
  - `test_put_image_uploads_png_to_bucket_with_content_type`: stub storage records `upload("<id>.png", b"...", {"content-type": "image/png"})` on bucket `verix-documents`.
  - `test_insert_document_writes_to_verix_documents_table`: the stub table records the row dict passed to `insert`.
  - `test_get_document_returns_result_dict_or_none`: stub returns `data=[{"result": {...}}]` and `data=[]`.
  - `test_list_documents_orders_by_created_at_desc_and_selects_summary_columns`.
  - `test_download_of_missing_object_returns_none`: stub raises `StorageApiError("Object not found", "not_found", 404)`; `get_image` returns `None`.
  - `test_other_failures_become_storage_unavailable`: parametrize stub raising `postgrest.exceptions.APIError`, `StorageApiError(..., 500)`, `httpx.ConnectError`; each call raises `StorageUnavailable`.
  - `test_storage_unavailable_message_never_contains_the_key_or_url`: stub raises `Exception` whose text contains `"SECRET-KEY-123"` and `"https://x.supabase.co"`; `str(exc.value)` contains neither.
  - `test_make_store_requires_both_variables`: parametrize env missing/blank/whitespace for each variable; `pytest.raises(StorageNotConfigured)` and the message names `SUPABASE_URL` / `SUPABASE_SERVICE_KEY` but does not contain the value of the other variable when it is set.
  - `test_make_store_rejects_non_https_url`: `http://x.supabase.co` raises `StorageNotConfigured`.

- [ ] **Step 2: Run** `python -m pytest tests/test_supabase_backend.py -q` — expect FAIL (module missing).

- [ ] **Step 3: Implement** `app/supabase_backend.py`. Translate `postgrest.exceptions.APIError`, `storage3.exceptions.StorageException`, `httpx.HTTPError` and `OSError` into `StorageUnavailable("Storage request failed: <operation name>")` raised `from None` (fixed text, never the original message). A `StorageApiError` whose `status` is 404 or whose `code` is `not_found`/`NoSuchKey` means a missing object: return `None` from `get_image`. Use `.select(...).eq("id", doc_id).limit(1).execute().data` for `get_document`. `make_store` strips values and never includes a value in an error.

- [ ] **Step 4: Install and run**: `cd backend && pip install -r requirements.txt && python -m pytest tests/test_supabase_backend.py -q` — expect PASS.

- [ ] **Step 5: Commit** `git add backend/app/supabase_backend.py backend/tests/test_supabase_backend.py backend/requirements.txt && git commit -m "supabase backend and store factory"` (with attribution).

---

### Task 3: Wire the store into the API

**Files:**
- Modify: `backend/app/main.py`
- Create: `backend/tests/conftest.py`
- Modify: `backend/tests/test_api.py` (`test_original_upload_is_not_kept`, and the test around line 247 that scans `data_dir` for a stored key)
- Test: `backend/tests/test_api_storage_errors.py`

**Interfaces:**
- Consumes: `Store`, `StorageUnavailable`, `make_store`, `MemoryBackend`.
- Produces: `create_app(data_dir=None, vision=None, http_client=None, store: Store | None = None) -> FastAPI` (`store` defaults to `make_store(os.environ)`); routes unchanged; the image route returns `Response(content=bytes, media_type="image/png")`; a handler maps `StorageUnavailable` to HTTP 503 with body `{"detail": "Storage is unavailable. Try again shortly."}`. `conftest.py` provides an autouse fixture `memory_backend` that replaces `app.main.make_store` with a factory returning `Store(MemoryBackend())` and yields that backend.

- [ ] **Step 1: Write failing tests** in `test_api_storage_errors.py` (using an explicit `create_app(store=Store(FailingBackend(...)))`):
  - `test_upload_returns_503_when_storage_is_down`: `put_image` raises `StorageUnavailable`; status 503; `detail == "Storage is unavailable. Try again shortly."`; the `uploads` folder under `data_dir` is empty.
  - `test_get_and_list_return_503_when_storage_is_down`.
  - `test_503_body_never_contains_the_service_key`: backend raises `StorageUnavailable` built from a message that was already sanitized, and a second case where the backend raises a plain `RuntimeError("SECRET-KEY-123")` — the plain case must surface as a 500 whose body does not contain `SECRET-KEY-123` (FastAPI default body).
  - `test_image_route_streams_bytes_without_redirect`: `response.status_code == 200`, `content-type == image/png`, no `location` header.
  - Update `test_original_upload_is_not_kept` to assert `list((tmp_path/"data"/"uploads").iterdir()) == []` and `len(memory_backend.images) == 1`; extend the stored-key test to also assert the key string is absent from `json.dumps(memory_backend.rows)` and from the image bytes' repr is unnecessary (rows only).

- [ ] **Step 2: Run** `python -m pytest tests/test_api_storage_errors.py -q` — expect FAIL.

- [ ] **Step 3: Implement** the `main.py` changes and `conftest.py`. Remove the `Store(str(data_dir / "verix.db"), data_dir / "pages")` line; keep `uploads` under `data_dir`; the image route calls `store.image_bytes` and 404s on `None`.

- [ ] **Step 4: Run the whole backend suite** `python -m pytest -q` — expect `167 passed` plus the new tests, none failing.

- [ ] **Step 5: Commit** `git add backend && git commit -m "api uses the supabase store; 503 when storage is down"` (with attribution).

---

### Task 4: Create the table in the Supabase project

**Files:**
- Create: `backend/migrations/001_verix_documents.sql`

**Interfaces:** Produces table `public.verix_documents` used by `SupabaseBackend.TABLE`.

- [ ] **Step 1: Write the migration file** with exactly:
```sql
create table public.verix_documents (
  id text primary key check (id ~ '^[0-9a-f]{32}$'),
  filename text not null,
  created_at timestamptz not null default now(),
  result jsonb not null,
  verified int not null,
  recovered int not null,
  needs_review int not null
);
create index verix_documents_created_at_idx on public.verix_documents (created_at desc);
alter table public.verix_documents enable row level security;
revoke all on public.verix_documents from anon, authenticated;
```
- [ ] **Step 2: Apply** it with the Supabase connector `apply_migration` (name `create_verix_documents`) on project `smqpdxnccwiewvfbwzum`.
- [ ] **Step 3: Verify** with `list_tables` (verbose) that `verix_documents` exists with RLS enabled and the seven columns, and with `get_advisors` (security) that no new finding names `verix_documents` other than "RLS enabled, no policy" (info), which is intended.
- [ ] **Step 4: Commit** `git add backend/migrations && git commit -m "migration: verix_documents table"` (with attribution).

---

### Task 5: Live check script, docs and environment example

**Files:**
- Create: `backend/scripts/check_supabase.py`
- Modify: `backend/.env.example`, `README.md`, `CLAUDE.md`

**Interfaces:** Consumes `make_store`, `SupabaseBackend`. Produces a script exiting 0 only if every step below passes.

- [ ] **Step 1: Write `check_supabase.py`** (reads `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` from the environment, prints no value of either). It saves a small result and PNG under a fresh `uuid4().hex` id, reads both back and compares, lists and finds the id, checks `get_image` of an unknown valid id returns `None`, then removes its own row and object in a `finally`. It prints one `ok`/`FAIL` line per step.
- [ ] **Step 2: Update docs.** `.env.example`: add `SUPABASE_URL=` and `SUPABASE_SERVICE_KEY=` with the comment "server only; never in the browser or git". README Settings table: add both variables, change `VERIX_DATA_DIR` to "temporary uploads" and remove "Where results and page images are stored"; add a "Storage" section (project table and bucket names, the migration file, HTTPS-only, RLS with no policies, how to run the check). CLAUDE.md: layout line `db` (Supabase) and a security bullet for the service key; add `SUPABASE_*` to run steps; update the Status line with the new test count.
- [ ] **Step 3: Run the script.** This cloud session has the host allowed but not the service key. Run `cd backend && SUPABASE_URL=https://smqpdxnccwiewvfbwzum.supabase.co SUPABASE_SERVICE_KEY=... python scripts/check_supabase.py` once the key is available (the user supplies it via the session's credential form, or runs it themselves). Expected: every line `ok`, exit 0. If the key is not available, say so plainly in the report and mark the live check as not run.
- [ ] **Step 4: Verify the whole thing**: `cd backend && python -m pytest -q` (all pass) and `cd ../frontend && npm test && npm run build` (33 pass, build clean). The frontend is untouched.
- [ ] **Step 5: Commit** `git add backend README.md CLAUDE.md && git commit -m "live supabase check, docs and env example"` (with attribution).
