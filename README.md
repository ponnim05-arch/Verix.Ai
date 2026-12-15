# VERIX

Self-healing document verification. VERIX reads an invoice, checks every field, tries to recover anything it cannot verify, and reports each value with its evidence. If it cannot verify a value, it says so and leaves the decision to a human. It never guesses.

Each field ends in exactly one status:

| Status | Meaning |
|---|---|
| **Verified** | Confirmed by a cross-check (for example subtotal + GST = total). Invoice number and customer name have no cross-check, so they are verified on high OCR confidence alone. Date and GSTIN checks only test the format |
| **Recovered** | The first read failed or was doubtful; a re-read was confirmed by the rules |
| **Needs review** | Could not be verified; the original read is kept for the reviewer and no value is invented |

## What Phase 1 does

- Upload PDF, JPG, JPEG or PNG (max 15 MB). Page 1 is processed and the result says so for longer PDFs.
- OCR (Tesseract), field extraction, and rules: totals, GST slab, date, GSTIN format. The GST slab is a plausibility check only: it can flag a field but never verifies one, so an invoice whose total cannot be verified sends subtotal and tax to review too.
- A missing Tesseract returns HTTP 503; an OCR failure on a page is listed in the result's warnings.
- Bounded recovery per field: enhanced re-read, enlarged re-read, then an optional vision model.
- A web UI with the document, the highlighted source region, per-field status, every recovery attempt, and the checks.

It does not yet have the review queue, batch upload, other document types, login, or the evaluation dashboard. Those are Phases 2 to 4.

## Install

You need Python 3.11+, Node 20+, and Tesseract (`apt install tesseract-ocr`, or `brew install tesseract`).

```bash
pip install -r backend/requirements.txt
cd frontend && npm install
```

## Run

```bash
# terminal 1: API on port 8000
cd backend && cp -n .env.example .env   # then edit .env with your keys (it is git-ignored)
set -a && . ./.env && set +a
uvicorn app.main:create_app --factory --port 8000

# terminal 2: web UI on port 5173 (proxies /api to the API)
cd frontend && npm run dev
```

Open http://localhost:5173. The sidebar reaches every module: Overview, Upload (with sample invoices), Library, Review queue, Recovery logs, Reports and Settings. A person's review is shown as "Reviewed by you" and never turns a field green. Light and dark themes follow your system and can be toggled in the sidebar. To try the demo scenarios, generate invoices with known answers:

```bash
cd backend && python -c "
import sys; sys.path.insert(0, 'tests')
from decimal import Decimal; from pathlib import Path
from make_fixtures import make_invoice
S, T = Decimal('21186'), Decimal('3814')
make_invoice(Path('clean.png'), subtotal=S, tax=T)
make_invoice(Path('blurred.png'), subtotal=S, tax=T, blur_total=True)
make_invoice(Path('misread.png'), subtotal=S, tax=T, total_text='Rs. 2,500.00')
"
```

With no vision key, `blurred.png` and `misread.png` show the total as **Needs review**. With a key, VERIX asks the vision model to read the damaged region and accepts the answer only if the rules confirm it.

## Settings

Put these in your environment (never in code, and never commit a key):

| Variable | Purpose | Default |
|---|---|---|
| `VERIX_VISION_PROVIDER` | `openrouter` or `nvidia` to enable the vision step | `none` |
| `OPENROUTER_API_KEY` | Your OpenRouter key (used when the provider is `openrouter`) | unset (vision off) |
| `NVIDIA_API_KEY` | Your NVIDIA API catalog key (used when the provider is `nvidia`) | unset (vision off) |
| `VERIX_VISION_MODEL` | Vision model id for the chosen provider | `qwen/qwen4-35b-a3b` (OpenRouter), `nvidia/nemotron-nano-12b-v2-vl` (NVIDIA) |
| `VERIX_VISION_REASONING_EFFORT` | OpenRouter only: reasoning effort sent to the model; `omit` leaves it out (some models reject `none`) | `none` |
| `VERIX_ENCRYPTION_KEY` | Urlsafe base64 of 32 random bytes; encrypts everything stored. See Storage | unset (a key file is created in the data dir) |
| `VERIX_REQUIRE_KEY` | `1` makes the server refuse to start without `VERIX_ENCRYPTION_KEY` (use this in production) | unset |
| `VERIX_DB_PATH` | Where the SQLite file lives | `<VERIX_DATA_DIR>/verix.sqlite3` |
| `VERIX_UPLOADS_PER_10MIN` | Uploads (and samples) allowed per workspace in 10 minutes; `0` turns the limit off | `20` |
| `VERIX_UPLOADS_PER_IP_10MIN` | The same limit per client address, so sending no cookie does not give a fresh quota; `0` turns it off | `60` |
| `VERIX_TRUST_PROXY` | `1` when a trusted proxy (Vercel, nginx) sits in front: the client address is then the last `X-Forwarded-For` entry the proxy appended. Otherwise the socket address is used and the header is ignored. The Docker image sets it to `1` | unset |
| `VERIX_MAX_DOCS_PER_WORKSPACE` | Stored documents per workspace; at the cap an upload gets 409 "Delete some documents". `0` turns it off | `200` |
| `VERIX_MAX_OCR_JOBS` | Documents read in parallel server-wide (1 to 16); size it to the container's memory | `2` |
| `VERIX_DATA_DIR` | Data directory: the database, the key file (when no env key) and temporary uploads | `./data` |

Uploaded originals are deleted after processing; only the page image and the result are kept, encrypted, in SQLite (see Storage below).

## Storage

Results and page images are kept in one SQLite file (`VERIX_DB_PATH`, default `data/verix.sqlite3`, WAL mode, secure delete on). There is no external database.

- **Encrypted:** the filename, the full result JSON and the page image are each encrypted with AES-256-GCM (a fresh random nonce per value; the column and document id are bound in as associated data, so a value copied to another row or column fails to decrypt). A damaged or tampered value gives HTTP 503 "Storage is unavailable", never partial data.
- **Not encrypted:** the document id, a hash of the workspace token, the creation time and the three counts (verified, recovered, needs review). The library list and stats need them. Someone holding the file can see how many documents exist and their counts, not what is in them.
- **Temporary upload:** while a file is being read (a few seconds) the original sits unencrypted in `data/uploads` and is deleted in a `finally` block as soon as processing ends. It is never stored.
- **Key:** set `VERIX_ENCRYPTION_KEY` to a urlsafe base64 string of 32 random bytes:
  `python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`.
  If it is unset and `VERIX_REQUIRE_KEY` is not `1`, a key is generated once into `<data dir>/verix.key` (mode 0600) and reused. The server logs at startup whether the key came from the environment or from the key file (never the key). The key is never returned or stored in the database.
- **For any real deployment, set `VERIX_ENCRYPTION_KEY` and `VERIX_REQUIRE_KEY=1`.** A key file next to the database is only for local use: anyone who holds the volume or a backup holds the key too, and on an ephemeral disk both the key file and the database are created fresh on each start, so every restart loses all stored documents.
- **On Vercel** the SQLite file lives on the instance-local disk (`/data` or the temp directory). It resets whenever the instance is replaced (a new deploy, a scale event or a cold start), so documents saved there are not durable. Use a host with a persistent volume if you need the data to survive.
- **Losing the key loses the data.** There is no recovery. Back up the key and the `.sqlite3` file (with its `-wal` file, or after a clean shutdown) separately, in different places.
- **Workspaces:** each browser gets a random token in an HttpOnly, SameSite=Lax cookie `verix_ws` (Secure over HTTPS). Only its SHA-256 is stored. Every read, delete and stat is scoped to it, so on a public link one visitor cannot list or open another's documents. Clearing cookies means losing access to that workspace's documents (they stay encrypted on disk). Real accounts come in Phase 4.
- **Deleting:** `DELETE /api/documents/{id}` removes one document, `DELETE /api/documents` removes every document in your workspace. `GET /api/stats` returns your totals.
- **Unrelated to the Settings page key:** the per-user vision key on the Settings page is a browser-held OpenRouter or NVIDIA key and is never stored on the server.

## API

All endpoints are scoped to your workspace cookie. Errors are fixed strings that never echo what you sent.

| Endpoint | What it does |
|---|---|
| `GET /api/health` | `{"status":"ok"}`, no storage access |
| `POST /api/documents` | Upload a PDF, JPG or PNG (max 15 MB, rejected by `Content-Length` before it is read). 201 with the result, including a server-built `events` timeline. 429 when over the upload limit or the server is busy, 409 when the workspace is full. A page over 16 megapixels is a 422; a smaller page whose long side exceeds 4000 px is downscaled to 4000 px before reading |
| `GET /api/documents`, `GET /api/documents/{id}`, `DELETE ...`, `GET .../image` | Library list (with `created_at`), one result, delete, page image |
| `PUT /api/documents/{id}/fields/{field}/review` | `{decision: confirmed or corrected, value, note?}` on a field that needs review. It records your decision in `review` and a `review` event; the field stays `needs_review` and is never shown as verified. 409 if the field was verified by the machine; "confirmed" must equal the machine reading |
| `DELETE /api/documents/{id}/fields/{field}/review` | Remove that review |
| `GET /api/documents/{id}/export?format=json\|csv` | One document. Read-only: it records nothing |
| `GET /api/export?format=json\|csv` | Every document in your workspace |
| `GET /api/samples`, `POST /api/samples/{name}` | Generated demo invoices (`clean`, `blurred_total`, `wrong_total`, `missing_total`, `bad_gstin`) run through the same pipeline as an upload |
| `GET /api/stats`, `DELETE /api/documents` | Your totals; delete everything in your workspace |

CSV columns: `document_id, filename, field, status, original_value, final_value, human_decision, human_value, verification`. Cells that start with `=`, `+`, `-`, `@`, tab or CR get a leading `'` so a spreadsheet never runs them as formulas. The download is always named `verix-export.csv` or `.json`. Review notes are kept out of exports and events.

Vision headers (`X-Vision-Provider`, `X-Vision-Key`, `X-Vision-Model`) are validated server-side: a key is 8 to 400 visible ASCII characters without spaces, a model matches `[A-Za-z0-9._:/-]{1,100}`, and a key or model without a provider is a 422. The upload limit is in memory per process, so it resets on restart and is per server instance.

## Settings page: every user brings their own provider and key

Open **Settings** in the app and choose:

- **Use the server's setting**: whatever the operator set with the environment variables above (the default).
- **Off**: damaged fields go to human review, with no model call.
- **OpenRouter (my key)** or **NVIDIA (my key)**: paste your own key and, optionally, a model name.

How it works, and what to tell your users:

- The key is saved in that person's browser only (local storage) and sent as the `X-Vision-Key` header, with `X-Vision-Provider` and optionally `X-Vision-Model`, on that person's own uploads.
- The server uses it for that one request and never stores or logs it. It is not in the result, the database or the page images. Provider addresses are fixed in the server, so a user cannot point it at another host.
- If the provider rejects a key, runs out of credit, times out or is unreachable, the result shows a warning saying which (never the key). The affected fields still go to review.
- Switching provider on the page clears the key and model, so a key is never sent to a different provider.
- Keys on this page are held in the browser, so clearing site data removes them, and they do not follow a user to another device. Keys stored on the server per user come with login in Phase 4.

For a deployment:

- Serve the app over **HTTPS only**. The key travels in a request header, and plain HTTP would expose it.
- Make sure your reverse proxy and any access log do not record request headers, or at least not `X-Vision-Key`.
- The operator's own key (`OPENROUTER_API_KEY` or `NVIDIA_API_KEY`) is optional. Leave it unset if users should bring their own; they can still choose a provider here.
- A shared computer keeps the key in that browser profile, so users on shared machines should use **Clear** when done.

## Choosing the vision model

Only one vision provider is active at a time. The NVIDIA request format follows NVIDIA's documented chat-completions API; it has not been run against the live service from this workspace, and its default model is untested on blurred digits.

The default model has **not** been tested on blurred digits yet. Compare the candidates with your own key:

```bash
OPENROUTER_API_KEY=... python backend/scripts/compare_vision_models.py \
  --models qwen/qwen4-35b-a3b,moonshotai/kimi-k3.1-pro,google/gemini-4-hydrogen

NVIDIA_API_KEY=... python backend/scripts/compare_vision_models.py \
  --provider nvidia --models nvidia/nemotron-nano-12b-v2-vl
```

It prints the match rate, "unknown" rate, wrong-answer rate and speed per model. Choose the lowest wrong-answer rate first, then the highest match rate, then price, and set it as `VERIX_VISION_MODEL`. Record the table here:

| Model | Match | Unknown | Wrong | Mean seconds |
|---|---|---|---|---|
| _run the script and fill in_ | | | | |

## Tests

```bash
cd backend && pytest        # backend, including API and acceptance tests
cd frontend && npm test     # router, ribbon, review form, pages, api client (123 tests)
```

## Notes

- Tesseract's confidence on long codes such as a GSTIN is often low even on clean text, so a clean invoice may show GSTIN as **Recovered**: it was re-read and confirmed. The log shows the low first read. Thresholds are in `backend/app/confidence.py` and are meant to be tuned.
- The shared contract is `shared/document-result.schema.json`, generated from `backend/app/schema.py` (`python backend/scripts/export_schema.py`). Frontend types come from it (`npm run gen:types`).
- Design: `docs/superpowers/specs/2026-12-13-verix-design.md`. Plan: `docs/superpowers/plans/`.
