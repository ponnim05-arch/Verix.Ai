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

Open http://localhost:5173 and upload an invoice. To try the demo scenarios, generate invoices with known answers:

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
| `VERIX_VISION_MODEL` | Vision model id for the chosen provider | `openai/gpt-6.1-terra` (OpenRouter), `nvidia/nemotron-nano-12b-v2-vl` (NVIDIA) |
| `VERIX_VISION_REASONING_EFFORT` | OpenRouter only: reasoning effort sent to the model; `omit` leaves it out (some models reject `none`) | `none` |
| `VERIX_DATA_DIR` | Where results and page images are stored | `./data` |

Uploaded originals are deleted after processing; only the page image and the result are kept.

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
  --models openai/gpt-6.1-terra,moonshotai/kimi-k3.1-pro,google/gemini-4-hydrogen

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
cd frontend && npm test     # components and upload page
```

## Notes

- Tesseract's confidence on long codes such as a GSTIN is often low even on clean text, so a clean invoice may show GSTIN as **Recovered**: it was re-read and confirmed. The log shows the low first read. Thresholds are in `backend/app/confidence.py` and are meant to be tuned.
- The shared contract is `shared/document-result.schema.json`, generated from `backend/app/schema.py` (`python backend/scripts/export_schema.py`). Frontend types come from it (`npm run gen:types`).
- Design: `docs/superpowers/specs/2026-12-13-verix-design.md`. Plan: `docs/superpowers/plans/`.
