# VERIX Phase 1: Core Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A working VERIX that reads an uploaded invoice, validates every field, recovers bad ones through a bounded chain, and shows each field's status and evidence in a minimal web UI.

**Architecture:** A FastAPI backend runs a pipeline (load, OCR, extract, rules, confidence, recovery) and stores results in SQLite. Every result uses one pydantic schema, exported as JSON Schema for the React frontend. The vision step is a plug-in; with no key it returns nothing and the field goes to `needs_review`.

**Tech Stack:** Python 3.13, FastAPI, pydantic v2, pytesseract (Tesseract 5.3.4 is installed), OpenCV, PyMuPDF, Pillow, SQLite, pytest; React + Vite + TypeScript, vitest.

**Spec:** `docs/superpowers/specs/2026-12-13-verix-design.md`

**Scope note:** The spec has four phases. This plan covers Phase 1 only. Phases 2 (review queue, timeline, error injection), 3 (breadth) and 4 (trust) each get their own plan once Phase 1 runs, so the thresholds below can be tuned on real output first.

## Global Constraints

- Field status is exactly one of `verified`, `recovered_verified`, `needs_review`. A value never changes state silently.
- Never invent a missing value or silently replace an uncertain one. An unverifiable field is `final_value = None` with `needs_review`.
- A recovered value is accepted only if an independent check confirms it (rules pass with it AND it was re-read from the source region). A value derived only from arithmetic is never final.
- Every change is logged: old value, new value, method, reason, source location.
- Retries are bounded: at most 3 attempts per field and 15 seconds per field (my call; tune later).
- Supported uploads: PDF, JPG, JPEG, PNG.
- Without a vision API key the vision step must degrade to `needs_review`, never to a fake result.
- Colours: dark navy `#0B1F3A`, blue `#2563EB` primary actions, neutral `#F3F4F6` backgrounds, green `#16A34A` for verified and recovered, amber `#D97706` for needs review.
- Workspace has 2 CPU cores and no GPU: no local vision models.
- Starting thresholds (my call, to be tuned): `ACCEPT_THRESHOLD = 0.85`, `RETRY_THRESHOLD = 0.60`.

## Review Focus

Likely to bite a person, in order; each has a test in the owning task.

1. Blank or unreadable page: all fields `needs_review`, no crash (Task 7).
2. Corrupt, unsupported or oversized upload: clean 4xx error, not a 500 (Tasks 3, 8).
3. Amount formats: `Rs. 25000/-`, `1,25,000.50`, and OCR letter confusion like `25,OOO` returns `None`, never a guessed number (Task 2).
4. Vision provider that raises, times out or returns junk: pipeline still finishes with `needs_review` (Tasks 6, 9).
5. Multi-page PDF: only page 1 is processed, and the result says so in `warnings` (Task 7).

## File Structure

```
backend/
  requirements.txt
  app/{schema,money,rules,loader,ocr,extract,confidence,recovery,pipeline,vision,db,main}.py
  tests/{make_fixtures.py, test_*.py}
shared/document-result.schema.json
frontend/ (Vite React TS)  src/{api.ts, types.ts, components/, pages/}
README.md
```

---

### Task 1: Scaffold and shared schema

**Files:**
- Create: `backend/requirements.txt`, `backend/app/__init__.py`, `backend/app/schema.py`, `.gitignore`
- Test: `backend/tests/test_schema.py`

**Interfaces:**
- Produces (all in `app/schema.py`):
  - `FieldStatus(str, Enum)`: `VERIFIED="verified"`, `RECOVERED_VERIFIED="recovered_verified"`, `NEEDS_REVIEW="needs_review"`
  - `Source(page: int, bbox: tuple[int,int,int,int])`
  - `Attempt(attempt: int, method: Literal["ocr","enhance_reocr","alt_ocr","vision_model"], result: str|None, confidence: float)`
  - `FieldRecord(field: str, original_value: str|None, final_value: str|None, status: FieldStatus, source: Source|None, recovery_history: list[Attempt]=[], verification: str|None=None, reviewed_by: str|None=None)`
  - `RuleResult(name: str, passed: bool, detail: str, fields: list[str])`
  - `DocumentResult(id: str, filename: str, fields: list[FieldRecord], rule_results: list[RuleResult], warnings: list[str]=[])`

- [ ] **Step 1: `git init`, add `.gitignore` (venv, node_modules, data/, `__pycache__`), `backend/requirements.txt` (fastapi, uvicorn, python-multipart, pydantic>=2, pytesseract, opencv-python-headless, pymupdf, pillow, numpy, httpx, pytest). Install with `pip install --break-system-packages -r backend/requirements.txt`.**
- [ ] **Step 2: Write failing tests in `test_schema.py`:**
  - `test_needs_review_requires_null_final_value`: `FieldRecord(field="total", original_value="2,500", final_value="25,000", status=NEEDS_REVIEW)` raises `ValidationError`
  - `test_verified_requires_verification_text`: status `VERIFIED` with `verification=None` raises
  - `test_recovered_requires_history`: status `RECOVERED_VERIFIED` with empty `recovery_history` raises
  - `test_valid_recovered_roundtrips_json`: a valid record survives `model_validate_json(model_dump_json())` unchanged
- [ ] **Step 3: Run `cd backend && pytest tests/test_schema.py -v`. Expected: FAIL (module missing).**
- [ ] **Step 4: Implement the models above in `app/schema.py`. Enforce the three rules in a pydantic `model_validator(mode="after")` on `FieldRecord`.**
- [ ] **Step 5: Run the tests. Expected: 4 PASS.**
- [ ] **Step 6: Commit** `git add -A && git commit -m "scaffold backend and shared schema"`

---

### Task 2: Amount parsing and validation rules

**Files:**
- Create: `backend/app/money.py`, `backend/app/rules.py`
- Test: `backend/tests/test_money.py`, `backend/tests/test_rules.py`

**Interfaces:**
- Consumes: `RuleResult` (Task 1)
- Produces:
  - `parse_amount(text: str) -> Decimal | None`
  - `check_totals(subtotal: Decimal|None, tax: Decimal|None, total: Decimal|None, tolerance: Decimal = Decimal("1.00")) -> RuleResult` (name `"totals"`, fields `["subtotal","tax","total"]`)
  - `check_gst_rate(subtotal: Decimal|None, tax: Decimal|None) -> RuleResult` (name `"gst_rate"`; passes if tax/subtotal is within 0.5 percentage points of 0, 5, 12, 18 or 28 percent)
  - `check_date(text: str|None, today: date) -> RuleResult` (name `"date"`; formats `dd/mm/yyyy`, `dd-mm-yyyy`, `yyyy-mm-dd`; fails if invalid or after `today`)
  - `check_gstin(text: str|None) -> RuleResult` (name `"gstin"`; regex `^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$`, format only)
  - A missing input (`None`) returns `passed=False` with a detail saying which input is missing.

- [ ] **Step 1: Write failing tests with these exact values:**
  - `parse_amount("Rs. 1,25,000.50") == Decimal("125000.50")`; `parse_amount("₹25,000") == Decimal("25000")`; `parse_amount("25000/-") == Decimal("25000")`
  - `parse_amount("25,OOO") is None`; `parse_amount("") is None`; `parse_amount("abc") is None` (never normalize letters to digits)
  - `check_totals(Decimal("21186"), Decimal("3814"), Decimal("25000")).passed is True`; with total `Decimal("2500")` it fails and `detail` contains `"25000"`
  - `check_gst_rate(Decimal("21186"), Decimal("3814")).passed is True`; `check_gst_rate(Decimal("21186"), Decimal("1000")).passed is False`
  - `check_date("31/02/2025", date(2026,12,13)).passed is False`; `check_date("14/03/2030", date(2026,12,13)).passed is False`; `check_date("14/03/2025", ...)` passes
  - `check_gstin("27AAPFU0939F1ZV").passed is True`; `check_gstin("27AAPFU0939F1Z").passed is False`
- [ ] **Step 2: Run `pytest tests/test_money.py tests/test_rules.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement `parse_amount` (strip currency markers `Rs.`, `₹`, `INR`, trailing `/-`, spaces and commas, then `Decimal`; return `None` on any remaining non-numeric character) and the four rule functions.**
- [ ] **Step 4: Run the tests. Expected: PASS.**
- [ ] **Step 5: Commit** `git commit -am "amount parsing and validation rules"`

---

### Task 3: Synthetic invoice fixtures and document loader

**Files:**
- Create: `backend/tests/make_fixtures.py`, `backend/app/loader.py`
- Test: `backend/tests/test_loader.py`

**Interfaces:**
- Produces:
  - `make_invoice(path: Path, *, subtotal: Decimal, tax: Decimal, total_text: str|None = None, blur_total: bool = False, gstin: str = "27AAPFU0939F1ZV") -> dict[str, str]` in `make_fixtures.py`. Draws a 1654x2339 white page with labelled lines (`Invoice No`, `Date`, `Customer`, `Subtotal`, `GST`, `Total`, `GSTIN`) in DejaVuSans, amounts printed as `Rs. 25,000.00`. Returns the exact printed strings keyed `invoice_number, date, customer_name, subtotal, tax, total, gstin`. `blur_total` applies a Gaussian blur to the total's region only, with a sigma strong enough that plain OCR cannot parse it. `total_text` overrides the printed total.
  - `UnsupportedDocument(Exception)` and `load_pages(path: Path) -> list[np.ndarray]` in `loader.py` (BGR uint8; PDFs rendered at 200 dpi via PyMuPDF).

- [ ] **Step 1: Write failing tests:**
  - `test_png_loads_as_bgr_uint8`: shape `(2339, 1654, 3)`, dtype `uint8`
  - `test_pdf_loads_one_page`: save the PNG as PDF with Pillow, `len(load_pages(pdf)) == 1`
  - `test_txt_raises_unsupported` and `test_corrupt_pdf_raises_unsupported` (garbage bytes in `x.pdf`)
- [ ] **Step 2: Run `pytest tests/test_loader.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement both files. Wrap every PyMuPDF and OpenCV decode error into `UnsupportedDocument`.**
- [ ] **Step 4: Run the tests. Expected: PASS.**
- [ ] **Step 5: Commit** `git add -A && git commit -m "fixtures and loader"`

---

### Task 4: OCR and field extraction

**Files:**
- Create: `backend/app/ocr.py`, `backend/app/extract.py`
- Test: `backend/tests/test_ocr_extract.py`

**Interfaces:**
- Consumes: `make_invoice`, `load_pages` (Task 3)
- Produces:
  - `Word` dataclass `(text: str, conf: float, bbox: tuple[int,int,int,int])`; conf scaled 0..1
  - `ocr_words(image: np.ndarray, psm: int = 6) -> list[Word]` (drops empty text)
  - `ocr_region(image: np.ndarray, bbox: tuple[int,int,int,int], psm: int = 7) -> Word | None` (crops with 4 px padding)
  - `Candidate` dataclass `(field: str, text: str, conf: float, bbox: tuple[int,int,int,int])`
  - `extract_candidates(words: list[Word]) -> dict[str, Candidate]` with keys `invoice_number, date, customer_name, subtotal, tax, total, gstin`. For each label (match tokens case-insensitively; `Total` must not match inside `Subtotal`), take the words to the right on the same line. Missing fields are absent from the dict.

- [ ] **Step 1: Write failing tests:**
  - `test_clean_invoice_extracts_all_fields`: for a clean fixture, every key's `text` equals the ground truth string from `make_invoice`
  - `test_blank_page_extracts_nothing`: white image gives `{}`
  - `test_total_not_confused_with_subtotal`: `candidates["total"].text != candidates["subtotal"].text`
- [ ] **Step 2: Run `pytest tests/test_ocr_extract.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement with `pytesseract.image_to_data` (`output_type=DICT`).**
- [ ] **Step 4: Run the tests. Expected: PASS.**
- [ ] **Step 5: Commit** `git add -A && git commit -m "ocr and field extraction"`

---

### Task 5: Confidence scoring and consensus

**Files:**
- Create: `backend/app/confidence.py`
- Test: `backend/tests/test_confidence.py`

**Interfaces:**
- Produces:
  - `ACCEPT_THRESHOLD = 0.85`, `RETRY_THRESHOLD = 0.60`
  - `score_field(ocr_conf: float, rules_ok: bool|None, agreeing: int, total_methods: int) -> float` = `0.5*ocr_conf + 0.3*r + 0.2*(agreeing/total_methods)` where `r` is `1.0` if `rules_ok` is True, `0.0` if False, `0.5` if None
  - `decide(score: float) -> Literal["accept","retry","review"]` (`>= ACCEPT` accept; `>= RETRY` retry; else review)
  - `consensus(readings: list[str|None]) -> tuple[str|None, int]`: a value wins only if it appears at least twice and more than half of the non-None readings (compared after removing spaces); returns `(value, count)`, or `(None, max_count)` with no winner.

- [ ] **Step 1: Write failing tests:**
  - `score_field(0.95, True, 2, 2) == pytest.approx(0.975)`
  - `score_field(0.41, False, 1, 3) == pytest.approx(0.2717, abs=0.001)`
  - `decide(0.90) == "accept"`, `decide(0.70) == "retry"`, `decide(0.30) == "review"`
  - `consensus(["25,000","25,000","2,500"]) == ("25,000", 2)`; `consensus(["a","b","c"]) == (None, 1)`; `consensus(["25,000"]) == (None, 1)`; `consensus([None, None]) == (None, 0)`
- [ ] **Step 2: Run `pytest tests/test_confidence.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement as specified.**
- [ ] **Step 4: Run the tests. Expected: PASS.**
- [ ] **Step 5: Commit** `git add -A && git commit -m "confidence scoring and consensus"`

---

### Task 6: Recovery chain

**Files:**
- Create: `backend/app/recovery.py`
- Test: `backend/tests/test_recovery.py`

**Interfaces:**
- Consumes: `ocr_region` (Task 4), `Attempt` (Task 1)
- Produces:
  - `enhance(image: np.ndarray) -> np.ndarray` (denoise, CLAHE contrast, deskew within ±10°; same shape and dtype `uint8`; never raises on blank input)
  - `VisionProvider` Protocol: `read_region(self, image: np.ndarray, field: str) -> str | None`
  - `NullVisionProvider` (always returns `None`)
  - `RecoveryBudget` dataclass `(max_attempts: int = 3, max_seconds: float = 15.0)`
  - `RecoveryOutcome` dataclass `(value: str | None, verification: str | None, attempts: list[Attempt])`
  - `recover_field(image: np.ndarray, field: str, bbox: tuple[int,int,int,int], *, accept: Callable[[str], str | None], vision: VisionProvider, budget: RecoveryBudget = RecoveryBudget(), clock: Callable[[], float] = time.monotonic) -> RecoveryOutcome`
    - Attempts in order: `enhance_reocr` (enhance the crop, `ocr_region` psm 7), `alt_ocr` (2x enlarged crop, psm 8), `vision_model`.
    - `accept(candidate_text)` is the independent check supplied by the pipeline; it returns a verification note or `None`. Stop at the first reading it accepts.
    - Never raises: a vision exception or non-string reply is recorded as `result=None` and the chain moves on. Respect `max_attempts` and `max_seconds` (checked between attempts using `clock`).

- [ ] **Step 1: Write failing tests** (use a blurred-total fixture and a `FakeVision` that returns `"25,000.00"`):
  - `test_enhance_keeps_shape_and_dtype`, `test_enhance_on_blank_image_does_not_raise`
  - `test_vision_recovers_blurred_total`: `accept = lambda v: "ok" if v == "25,000.00" else None`; outcome `value == "25,000.00"`, last attempt method `"vision_model"`
  - `test_null_vision_returns_no_value`: `value is None`, attempts recorded, last `result is None`
  - `test_vision_exception_is_contained`: provider raises `RuntimeError`; no exception escapes, `value is None`
  - `test_budget_limits_attempts`: `max_attempts=1` gives `len(attempts) == 1`
  - `test_time_budget_stops_chain`: a fake clock that jumps 100 s after the first attempt gives `len(attempts) == 1`
  - `test_blurred_total_unreadable_without_recovery`: plain `ocr_region` on the blurred total does not parse with `parse_amount` (guards the fixture's blur strength)
- [ ] **Step 2: Run `pytest tests/test_recovery.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement `enhance` (OpenCV `fastNlMeansDenoisingColored` or `bilateralFilter`, CLAHE on L channel, deskew from `minAreaRect` of dark pixels) and `recover_field`.**
- [ ] **Step 4: Run the tests. Expected: PASS.**
- [ ] **Step 5: Commit** `git add -A && git commit -m "bounded recovery chain"`

---

### Task 7: Pipeline orchestration

**Files:**
- Create: `backend/app/pipeline.py`
- Test: `backend/tests/test_pipeline.py`

**Interfaces:**
- Consumes: everything from Tasks 1–6
- Produces: `process_document(path: Path, *, vision: VisionProvider | None = None, budget: RecoveryBudget = RecoveryBudget(), today: date | None = None) -> DocumentResult`
  - Loads page 1 only; if the PDF has more pages, add `"Only page 1 of N processed"` to `warnings`.
  - Always returns all 7 fields. A field with no candidate is `needs_review` with both values `None`.
  - Parse amounts, run all rules, score each field with `score_field`.
  - A field with a failing rule on it, or `decide(score) != "accept"`, goes through `recover_field`. The `accept` function re-runs the rules with the candidate substituted and returns a note only if every rule touching that field passes.
  - Recovered and accepted: `RECOVERED_VERIFIED`, `original_value` is the first OCR read, `final_value` the recovered text, history filled. Not recovered: `NEEDS_REVIEW`, `final_value=None`, `original_value` kept.
  - Fields with no rule (invoice number, customer name): `VERIFIED` only if confidence `>= ACCEPT_THRESHOLD`, with `verification="read from source region, confidence X (no cross-check rule)"`; otherwise they go to recovery and, without a check that can confirm them, end as `NEEDS_REVIEW` (my call).
  - A total derived only from subtotal + tax is never written as `final_value`.
  - Never raises on unreadable input.

- [ ] **Step 1: Write failing tests** (fixture amounts 21186 / 3814 / 25000; `FakeVision` returns `"25,000.00"`):
  - `test_clean_invoice_all_verified_no_attempts`
  - `test_blurred_total_with_vision_is_recovered_verified`: status `RECOVERED_VERIFIED`, `final_value == "25,000.00"`, `original_value` is not `"25,000.00"`, last attempt method `"vision_model"`, `verification` non-empty
  - `test_blurred_total_without_vision_needs_review`: `NullVisionProvider`; status `NEEDS_REVIEW`, `final_value is None`, `original_value` kept
  - `test_arithmetic_alone_never_becomes_final`: fixture whose total line is not drawn (override so the label is absent); total is `NEEDS_REVIEW` with `final_value is None` although subtotal + tax = 25000
  - `test_blank_page_all_needs_review_no_crash`
  - `test_multipage_pdf_warns`: 2-page PDF gives a `warnings` entry containing `"Only page 1 of 2"`
- [ ] **Step 2: Run `pytest tests/test_pipeline.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement. Keep one small helper per stage so each can be read on its own.**
- [ ] **Step 4: Run the tests. Expected: PASS.**
- [ ] **Step 5: Commit** `git add -A && git commit -m "pipeline orchestration"`

---

### Task 8: API, storage and shared JSON Schema

**Files:**
- Create: `backend/app/db.py`, `backend/app/main.py`, `backend/scripts/export_schema.py`, `shared/document-result.schema.json`
- Test: `backend/tests/test_api.py`, `backend/tests/test_schema_export.py`

**Interfaces:**
- Consumes: `process_document`, `DocumentResult`, `UnsupportedDocument`
- Produces:
  - `Store(db_path: str, files_dir: Path)` with `save(result: DocumentResult, page_png: bytes) -> None`, `get(doc_id: str) -> DocumentResult | None`, `image_path(doc_id: str) -> Path | None`, `list() -> list[DocumentSummary]` where `DocumentSummary(id, filename, verified: int, recovered: int, needs_review: int)`
  - `app = FastAPI()` in `main.py`, routes:
    - `POST /api/documents` (multipart `file`): 201 with `DocumentResult`; 415 for an unsupported extension; 413 above 15 MB; 422 for a corrupt document
    - `GET /api/documents/{id}`: 200 or 404
    - `GET /api/documents`: list of `DocumentSummary`
    - `GET /api/documents/{id}/image`: `image/png` of page 1
  - Vision provider chosen from env `VERIX_VISION_PROVIDER` (`none` default, `openrouter`, see Task 9). Data under `VERIX_DATA_DIR` (default `./data`).
  - `shared/document-result.schema.json` is `DocumentResult.model_json_schema()`.

- [ ] **Step 1: Write failing tests** (FastAPI `TestClient`, temp data dir):
  - `test_upload_clean_png_returns_201_with_seven_fields`
  - `test_upload_txt_returns_415`, `test_upload_corrupt_pdf_returns_422`, `test_upload_over_15mb_returns_413`
  - `test_get_unknown_id_returns_404`
  - `test_list_counts_statuses`
  - `test_image_endpoint_returns_png`
  - `test_committed_schema_is_up_to_date`: file content equals regenerated schema
- [ ] **Step 2: Run `pytest tests/test_api.py tests/test_schema_export.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement. Store `DocumentResult` as JSON in one SQLite table; save the page image as PNG under `files_dir`. `export_schema.py` writes the shared schema file.**
- [ ] **Step 4: Run the tests. Expected: PASS.**
- [ ] **Step 5: Commit** `git add -A && git commit -m "api, storage and shared schema"`

---

### Task 9: OpenRouter vision provider

**Files:**
- Create: `backend/app/vision.py`, `backend/scripts/compare_vision_models.py`
- Test: `backend/tests/test_vision.py`
- Modify: `backend/app/main.py` (provider selection)

**Interfaces:**
- Consumes: `VisionProvider` (Task 6)
- Produces: `OpenRouterVisionProvider(api_key: str, model: str = "openai/gpt-6.1-terra", client: httpx.Client | None = None, timeout: float = 10.0)` implementing `read_region(image, field) -> str | None`; and `make_provider(env: Mapping[str,str]) -> VisionProvider` returning `NullVisionProvider` unless `VERIX_VISION_PROVIDER=openrouter` and `OPENROUTER_API_KEY` is set. The model comes from env `VERIX_VISION_MODEL` and falls back to the default above.
- Choice of OpenRouter is my call (one key, many vision models). Before coding, check the current chat-completions image format in the OpenRouter docs, including how to turn reasoning off for the chosen model.
- Candidate models (prices per million input tokens, from OpenRouter on 2026-12-14): `openai/gpt-6.1-terra` ($1, default, reasoning can be set to none), `moonshotai/kimi-k3.1-pro` ($0.25), `google/gemini-4-hydrogen` ($0.75; only a batch-only listing was seen, so confirm the regular endpoint exists before using it). None has been tested on blurred digits yet; Step 5 decides.

- [ ] **Step 1: Write failing tests with `httpx.MockTransport` (no network):**
  - `test_returns_text_from_reply`: mocked reply content `" 25,000.00 "` returns `"25,000.00"`
  - `test_http_error_returns_none`, `test_timeout_returns_none`, `test_malformed_json_returns_none`, `test_empty_reply_returns_none`
  - `test_make_provider_without_key_is_null`: returns a `NullVisionProvider`
  - `test_prompt_asks_for_value_only_and_unknown_when_unsure`: the request body asks for only the value and for `UNKNOWN` if it cannot read it; a reply of `UNKNOWN` returns `None`
  - `test_make_provider_reads_model_from_env`: `VERIX_VISION_MODEL="moonshotai/kimi-k3.1-pro"` puts that model in the request body; with the variable unset the body uses `"openai/gpt-6.1-terra"`
- [ ] **Step 2: Run `pytest tests/test_vision.py -v`. Expected: FAIL.**
- [ ] **Step 3: Implement; encode the crop as a base64 PNG data URL. Never log the key.**
- [ ] **Step 4: Run the tests. Expected: PASS.**
- [ ] **Step 5: Compare candidate models.** Write `backend/scripts/compare_vision_models.py --models a,b,c` (needs a real `OPENROUTER_API_KEY`; exits with a clear message if it is missing). It builds 10 blurred-total fixtures with different amounts, sends each total crop to each model, and prints per model: exact-match rate (compared as `Decimal`), `UNKNOWN` rate, **wrong-answer rate**, and mean latency. Run it on the three candidates and record the table in the README. Choose the model with the lowest wrong-answer rate first, then the highest match rate, then price. A wrong answer is worse than `UNKNOWN`, even though the rules check would still catch it. Set the winner as the default in `OpenRouterVisionProvider`.
- [ ] **Step 6: Commit** `git add -A && git commit -m "openrouter vision provider and model comparison"`

---

### Task 10: Minimal frontend (Upload and Results)

**Files:**
- Create: `frontend/` (Vite React TS), `src/types.ts` (generated), `src/api.ts`, `src/components/{StatusChip,FieldTable,SourceOverlay}.tsx`, `src/pages/{UploadPage,ResultsPage}.tsx`
- Test: `frontend/src/components/*.test.tsx`

**Interfaces:**
- Consumes: the HTTP API (Task 8), `shared/document-result.schema.json`
- Produces:
  - `npm run gen:types` generates `src/types.ts` from the shared schema (`json-schema-to-typescript`)
  - `StatusChip({status})`: `verified` is green "Verified"; `recovered_verified` is green "Recovered"; `needs_review` is amber "Needs review"
  - `FieldTable({fields, onSelect})`: shows field, final value (or "Needs review" with the original read value labelled "Original read"), status chip, and an expandable recovery history
  - `SourceOverlay({imageUrl, bbox})`: draws the box scaled to the image's natural size
  - `UploadPage` (drag-and-drop, PDF/JPG/JPEG/PNG) posts the file and routes to `ResultsPage`: document on the left with overlay, `FieldTable` on the right. Header uses the navy colour from Global Constraints.
- Vite dev server proxies `/api` to `localhost:8000`.

- [ ] **Step 1: Scaffold with Vite, add vitest and Testing Library. Write failing tests:**
  - `StatusChip` renders each of the three labels with the right colour class
  - `FieldTable` renders `Needs review` and `Original read` for a record with `final_value: null`
  - `FieldTable` expands to show attempt methods for a recovered field
- [ ] **Step 2: Run `npm test`. Expected: FAIL.**
- [ ] **Step 3: Implement components and pages.**
- [ ] **Step 4: Run `npm test`. Expected: PASS.**
- [ ] **Step 5: Manually check in a browser:** start backend (`uvicorn app.main:app`) and frontend, upload a fixture, confirm statuses, overlay and history render; screenshot to confirm.
- [ ] **Step 6: Commit** `git add -A && git commit -m "minimal frontend"`

---

### Task 11: Phase 1 acceptance and README

**Files:**
- Create: `README.md`
- Test: `backend/tests/test_e2e.py`

- [ ] **Step 1: Write the end-to-end test through the API** (`TestClient`, fake vision injected via dependency override):
  - `test_e2e_clean_invoice`: all 7 fields verified
  - `test_e2e_blurred_total_recovered`: total `recovered_verified` with `"25,000.00"` and a vision attempt in its history
  - `test_e2e_blurred_total_no_key_needs_review`: total `needs_review`, `final_value is None`
- [ ] **Step 2: Run `pytest -v` (whole backend suite) and `npm test`. Expected: all PASS.**
- [ ] **Step 3: Write `README.md`:** install steps (including `apt install tesseract-ocr` note), env vars (`VERIX_VISION_PROVIDER`, `VERIX_VISION_MODEL`, `OPENROUTER_API_KEY`, `VERIX_DATA_DIR`), the model comparison table from Task 9, how to run both servers, how to generate fixtures, and what Phase 1 does and does not do.
- [ ] **Step 4: Commit** `git add -A && git commit -m "phase 1 acceptance tests and readme"`

---

## Self-Review

- **Spec coverage (Phase 1):** OCR and extraction (T4), cross-field rules (T2), per-field confidence and consensus (T5), recovery chain with budget (T6), status model and logging (T1, T7), honest escalation (T7), vision plug-in with null fallback (T6, T9), shared schema (T1, T8), real upload pipeline (T8), minimal UI with status chips and source box (T10). Phases 2–4 are deliberately out of scope (see Scope note).
- **Spec silence resolved as my calls:** thresholds, formula weights, attempt and time limits, OpenRouter as first provider with default vision model `openai/gpt-6.1-terra` (to be confirmed by the Task 9 comparison), rule-less fields verified at confidence >= 0.85, page 1 only with a warning.
- **Type consistency:** `FieldRecord`, `Attempt`, `RuleResult`, `RecoveryOutcome`, `VisionProvider.read_region` and `process_document` are named the same wherever used.
