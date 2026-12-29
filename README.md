# VERIX

VERIX checks an invoice for signs that it was changed, and shows the evidence. Upload a PDF or a photo; VERIX looks inside the file, at
the print, and at whether the invoice agrees with itself, and gives one of five results with the reasons, the places on the page, the
limits of every check and a PDF report. A person can then record a decision beside that result; the decision never changes it.

VERIX also reads the invoice by itself. **Nobody types, corrects or approves a value**, and it never invents one: a value is stored only
if it passes a verification gate, otherwise it ends `not_recoverable` with a plain reason.

| Page | What it is for |
|---|---|
| **Home** | What VERIX does and how |
| **Check Invoice** | Choose one invoice (or up to 20, each with its own result), then Start Analysis. Six stages, ticked when the server really reaches them |
| **Result** | The result, why, key findings (failed, suspicious, passed, inconclusive, not available), the page with marked places and zoom, what to do next, ten sections of evidence, your decision, report and evidence files |
| **Dashboard** | Counts of your own results, a trend, what waits for review, recent activity; filters for date, result, decision, number and file name |
| **History** | Every invoice, with the same filters, the report and deleting |
| **Organization** | Sign-in, members, roles (administrator, reviewer, employee) and the audit trail |
| **More tools** (footer) | The library, recovery logs, business report, assistant and settings |

## What it does

An upload answers `202` at once and a background job follows this loop for every field that is not already verified:
**detect** (rules, format, two readings agreeing) -> **diagnose** -> **heal** with the next untried strategy -> **verify**
through the gate. The UI shows the agent's steps live. Strategies: image clean-ups (contrast, deskew, binarize), an
enlarged re-read, the PDF text layer as a second reader, an optional vision model, a re-read constrained to the visible
characters, **derive** (calculate a missing amount from verified amounts of the same document) and **history** (fill
a vendor detail from earlier documents of your workspace). Limits keep it bounded: no identical attempt is repeated.

Each field ends in exactly one status:

| Status | Meaning |
|---|---|
| **Verified** | Read directly and confirmed by a rule (totals, date, GSTIN, tax rate format), or, for text with no rule (invoice number, names), read with OCR confidence of at least 0.85 and no conflicting reading. Only this status is green |
| **Auto-healed** | The first read failed; another strategy re-read the source region and the gate passed. The original reading and every attempt are kept |
| **Derived** | Calculated from verified or auto-healed amounts of the same document (for example total = subtotal - discount + shipping + tax); the formula and inputs are shown. Never used as an input to anything else |
| **Filled from history** | A vendor or customer detail taken from earlier documents of the same workspace that carry it (a matching GSTIN, or the same vendor name with the same address or phone in at least two documents). Never an invoice number, date or amount |
| **Not recoverable** | Nothing passed the gate. No value is stored and the reason is shown |

A document is `queued`, `running`, `done` or `failed`; a finished one is `complete` (no field is not recoverable) or `partial`.
When a related document arrives later, earlier documents with open fields are retried automatically.
A printed amount and a calculated one agree only within 0.01, or within 0.50 when the printed total is a whole number.

Fields: invoice number, date, vendor name, address, phone and e-mail, GSTIN, customer name, subtotal, discount,
shipping, tax rate, tax and total (line items are not extracted).

A PDF of several pages is read as one document (header from the first page, amounts from the last; up to 4 pages:
the first three and the last). Sideways, upside-down, tilted and shadowed images are straightened first.

## Authenticity check

The check looks at the original file, on its own (it never needs a "good copy" to compare with), before that file is deleted.

| Result | When |
|---|---|
| **Edited / Manipulation Detected** | A direct trace of a changed value: an older value under a white box, a text note over the total, an earlier version inside the PDF, a broken signature, an e-invoice QR code that disagrees with the page, digits copied from another place; or two different checks that point to the same value |
| **Potentially AI-Generated or Reconstructed** | The file itself says so: signed Content Credentials, or the name of an AI picture tool |
| **Suspicious / Requires Investigation** | Something is hard to explain innocently: sums or the amount in words do not fit, a value in a font of its own, an amount printed differently from its neighbours, an area the AI model marks |
| **Unverified / Insufficient Evidence** | No sign of tampering, but not enough to call it genuine (a poor photo, nothing on the page that confirms the total, or a photo without the AI model) |
| **Likely Genuine** | Every check for editing gave an answer and found nothing, the main fields were read, and something independent agrees with the total |

Measured on 54 genuine and 54 program-made forged files: with the AI model 43 of 54 forgeries were caught and 4 of 54 genuine files wrongly
flagged; without it 22 of 54 and 3 of 54 (photos and scans: 29 of 38 with it, 8 of 38 without). No forged file was called "Likely genuine". How far
these numbers can be trusted, and all limits, are in `docs/forensics.md`. "Likely
genuine" never proves who issued an invoice. A check that could not run is shown as "Not available", never as passed.

## Business report

These pages turn checked invoices into business figures. Every figure is worked out by plain code, never by an AI.

- **Business profile**: your business name, GSTIN, currency and the month your financial year starts. Optional Google sign-in
  keeps your invoices in an account, so you can open them on any device.
- **Sales and purchases**: put invoices you gave under Sales and bills you got under Purchases, several files at once.
- **Business report**: sales and purchases before tax by month and financial year, changes, tax printed on the invoices, the
  invoices behind each month, what changed and why, a PDF report and a CSV invoice list.
- **Totals and files** (under More tools) lists the files in two sections: invoices you only checked, and business files split into sales, purchases and not
  verified (in no figure, with the reason). You can delete one or several under Sales and purchases.
- **Profit and loss**: for every month and every year, `sales - purchases + change in unsold stock - expenses`, from every counted
  invoice, with a chart, a PDF and a CSV. Goods you still have are not a loss: their cost is added back when the invoices list
  items and quantities. When you buy under one name and sell under another ("Cotton Shirt" and "Mens Cotton Shirt") the page asks
  once if they are the same. Goods never sold under the same name are counted as a cost, and named.
- **Excel or CSV import** under Sales and purchases: one row per item. Rows that cannot be used are listed with the reason.
- **Assistant**: ask about your figures, ask about GST, or find an invoice by what it was for ("office furniture").

How it counts: an invoice uploaded twice counts once; a credit note subtracts; proforma invoices, quotations and debit notes are
left out; an invoice whose date, total or tax could not be read is left out and listed with the reason; currencies are never
added together. Sales minus purchases is not profit (the Profit and loss page works that out) and the tax is not a tax return.

How the assistant is kept honest: a written answer needs an AI key (your own, from the Settings page; the default models are
free). The assistant has full access to your own files and reports: the AI service receives them as text, with customer and
supplier names, but no page images and nothing of another user. Without a key, or when the AI fails, VERIX
answers common questions (sales, profit, customers, suppliers, expenses, an invoice number) from the records by code. An answer with a number or a "from A to B" that is not in your
records, or an amount that belongs to another customer or invoice, is thrown away. GST answers come only from 27 official pages (CBIC,
GST portal, Ministry of Finance, PIB; saved with their dates) and must cite them; without a key you get the official passages
themselves; a question they do not cover gets no answer. It is not professional tax advice. Free AI services may keep what they
are sent. Product matching and invoice search run on the server with a small model (`python scripts/fetch_model.py`, 22 MB; the
Docker image has it); without it VERIX compares words.

To try it: `cd backend && python scripts/make_business_set.py /tmp/shop` writes 25 synthetic invoices of a small shop and
`answers.csv`. Google sign-in needs `VERIX_GOOGLE_CLIENT_ID`, `VERIX_GOOGLE_CLIENT_SECRET` and `VERIX_PUBLIC_URL` (see
`backend/.env.example`); without them everything works per browser.

## Install

You need Python 3.11+, Node 20+, and Tesseract (`apt install tesseract-ocr`, or `brew install tesseract`).

```bash
pip install -r backend/requirements.txt
cd frontend && npm install
```

## Run

**On Windows:** double-click `start-verix.bat` (it gets the newest version with Git, then runs `start.py`). **Anywhere:** `python start.py`.
One window runs RapidOCR, the backend and the web page. It closes older copies (Windows), uses only free ports, installs packages when
their lists change, and opens the browser only after the page has reached the server it just started. By hand:

```bash
# terminal 1: API on port 8000
cd backend && cp -n .env.example .env   # then edit .env with your keys (it is git-ignored)
set -a && . ./.env && set +a
uvicorn app.main:create_app --factory --port 8000

# terminal 2: web UI on port 5173 (proxies /api to the API)
cd frontend && npm run dev
```

Open http://localhost:5173. The menu has three pages:

- **Home** says what VERIX does.
- **Check Invoice** takes one PDF, JPG or PNG, or a generated example, and shows three steps while it works. The **result**
  opens by itself: one outcome, the invoice with the suspicious places marked, key findings, evidence, a PDF report and what
  to do next.
- **History** lists every checked invoice with its result.

**See full details** at the foot of a result opens all 18 checks, every field with its source, evidence and recovery, and the
exports. **More tools**, at the foot of every page, leads to the Library, totals, Recovery logs, Reports, the business pages
and Settings. The theme is light; the dark theme is a switch at the foot of the page.

## Parts that need setup

Everything else works without them, and the pages say which of them this server has (Settings, "Checks that need extra setup").
`start.py` reads `backend/.env`: copy `backend/.env.example` to that name and fill in what you use. Never commit that file.

**The AI model for edited pictures** (DiffNet, ECCV 2026). Its weights are for **non-commercial use only** (CC BY-NC 4.0), so they are not
part of this project. Put the file at `backend/models/diffnet.onnx` and start again; `start.py` finds it. To make the file:

```bash
python -m venv diffnet-env
diffnet-env/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu     # Windows: diffnet-env\Scripts\pip
diffnet-env/bin/pip install timm safetensors onnx onnxruntime numpy
diffnet-env/bin/python backend/scripts/forensics/export_detector.py                    # Windows: diffnet-env\Scripts\python
```

It downloads 457 MB, needs about 7 GB of free memory once, and writes 230 MB. In use the model takes about 1.2 GB of memory, so it does
not fit a free 512 MB host.

**Sign in with Google, organizations and roles.** In the Google Cloud console (free, no billing) create an OAuth client of type "Web
application" with the redirect address `<VERIX_PUBLIC_URL>/api/session/google/callback`, and set `VERIX_GOOGLE_CLIENT_ID`,
`VERIX_GOOGLE_CLIENT_SECRET` and `VERIX_PUBLIC_URL` (with `start.py` usually `http://localhost:5173`). Then, on the page Organization:
create it, invite people by their Google address and give each a role. VERIX sends no e-mail: the invited person signs in and accepts.
Roles are enforced by the server (`backend/app/team.py`), not only hidden on the pages.

**The GST register.** There is no free official service for programs, and VERIX does not get round the GST portal's captcha. With an
account at an authorised provider, set `VERIX_GST_API_URL` and `VERIX_GST_API_KEY`. Without it only the form and check character of a
GSTIN are tested, and every report says so.

**The e-invoice portal's key** (`VERIX_IRP_CERTS`) verifies the signature inside an e-invoice QR code; **root certificates**
(`VERIX_SIGN_ROOTS`) tell who signed a PDF.

## Settings (environment)

Put these in your environment (never in code, and never commit a key). `backend/.env.example` lists them all.

| Variable | Purpose | Default |
|---|---|---|
| `VERIX_VISION_PROVIDER` | `openrouter` or `nvidia` to enable the vision strategy | `none` |
| `OPENROUTER_API_KEY` | Your OpenRouter key (used when the provider is `openrouter`) | unset (vision off) |
| `NVIDIA_API_KEY` | Your NVIDIA API catalog key (used when the provider is `nvidia`) | unset (vision off) |
| `VERIX_VISION_MODEL` | Vision model id for the chosen provider | `qwen/qwen4-35b-a3b` (OpenRouter), `nvidia/nemotron-3.5-super-vl-120b-a12b` (NVIDIA) |
| `VERIX_VISION_REASONING_EFFORT` | OpenRouter only: reasoning effort sent to the model; `omit` leaves it out (some models reject `none`) | `none` |
| `VERIX_HEAL_MAX_ATTEMPTS` | Healing attempts per field (1-50) | `8` |
| `VERIX_HEAL_MAX_SECONDS` | Healing time per document in seconds (1-3600) | `60` |
| `VERIX_HEAL_MAX_VISION_CALLS` | Vision-model calls per document (0-50) | `3` |
| `VERIX_HISTORY_MAX_DOCS` | Earlier documents of a workspace the history lookup reads; `0` turns history off | `100` |
| `VERIX_INLINE_JOBS` | `1` runs each job inside its upload request instead of a background thread (for serverless hosts such as Vercel, where background work is frozen once the response is sent). The request then lasts as long as OCR plus healing | unset |
| `VERIX_RULES` | Comma list of `totals,gst_rate,date,gstin,required,invoice_number`; a disabled rule is `not_applicable` | all |
| `VERIX_REQUIRED_FIELDS` | Fields the `required` rule insists on | `invoice_number,date,total` |
| `VERIX_ENCRYPTION_KEY` | Urlsafe base64 of 32 random bytes; encrypts everything stored. See Storage | unset (a key file is created in the data dir) |
| `VERIX_REQUIRE_KEY` | `1` makes the server refuse to start without `VERIX_ENCRYPTION_KEY` (use this in production) | unset |
| `VERIX_DB_PATH` | Where the SQLite file lives | `<VERIX_DATA_DIR>/verix.sqlite3` |
| `VERIX_DATA_DIR` | Data directory: the database, the key file (when no env key) and temporary uploads | `./data` |
| `VERIX_UPLOADS_PER_10MIN` | Uploads (and samples) allowed per workspace in 10 minutes; `0` turns the limit off | `20` |
| `VERIX_UPLOADS_PER_IP_10MIN` | The same limit per client address, so sending no cookie does not give a fresh quota; `0` turns it off | `60` |
| `VERIX_TRUST_PROXY` | `1` when a trusted proxy (Vercel, nginx) sits in front: the client address is then the last `X-Forwarded-For` entry the proxy appended. Otherwise the socket address is used and the header is ignored. The Docker image sets it to `1` | unset |
| `VERIX_MAX_DOCS_PER_WORKSPACE` | Stored documents per workspace; at the cap an upload gets 409 "Delete some documents". `0` turns it off | `200` |
| `VERIX_IRP_CERTS` | Public certificates of the e-invoice portal (a file or a folder); with them the signature of an e-invoice QR code is verified | unset (reported as not verified) |
| `VERIX_TAMPER_MODEL` | The AI model for edited pictures as an ONNX file (see above). Non-commercial licence; about 1.2 GB of memory | unset; `start.py` uses `backend/models/diffnet.onnx` when it is there |
| `VERIX_SIGN_ROOTS` | Root certificates (a file or a folder) of the authorities trusted for PDF signatures | unset (the signer is reported as not checked) |
| `VERIX_GST_API_URL`, `VERIX_GST_API_KEY` | A GST register service: an https address with `{gstin}` in it, and its key. `VERIX_GST_API_HEADER` names the header (default `Authorization`), `VERIX_GST_API_NOT_FOUND` a text that means "not registered" | unset (registration is reported as not checked) |
| `VERIX_MAX_OCR_JOBS` | Documents read in parallel server-wide (1 to 16); size it to the container's memory | `2` |

Uploaded originals are deleted when the job ends; only the page image, the result, the authenticity report and its small evidence pictures are kept, encrypted (see Storage below).

## Storage

Results and page images are kept in one SQLite file (`VERIX_DB_PATH`, default `data/verix.sqlite3`, WAL mode, secure delete on). There is no external database.

- **Encrypted:** the filename, the full result JSON and the page image are each encrypted with AES-256-GCM (a fresh random nonce per value; the column and document id are bound in as associated data, so a value copied to another row or column fails to decrypt). A damaged or tampered value gives HTTP 503 "Storage is unavailable", never partial data.
- **Not encrypted:** the document id, a hash of the workspace token, the creation time, the processing state and the four counts (verified, healed, filled, not recoverable). The library list and stats need them. Someone holding the file can see how many documents exist and their counts, not what is in them.
- **Temporary upload:** while a file is being read and healed (the length of the job: OCR plus healing) the original sits unencrypted in `data/uploads` and is deleted in a `finally` block as soon as processing ends. It is never stored.
- **Key:** set `VERIX_ENCRYPTION_KEY` to a urlsafe base64 string of 32 random bytes:
  `python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`.
  If it is unset and `VERIX_REQUIRE_KEY` is not `1`, a key is generated once into `<data dir>/verix.key` (mode 0600) and reused. The server logs at startup whether the key came from the environment or from the key file (never the key). The key is never returned or stored in the database.
- **For any real deployment, set `VERIX_ENCRYPTION_KEY` and `VERIX_REQUIRE_KEY=1`.** A key file next to the database is only for local use: anyone who holds the volume or a backup holds the key too, and on an ephemeral disk both the key file and the database are created fresh on each start, so every restart loses all stored documents.
- **On Vercel** the SQLite file lives on the instance-local disk (`/data` or the temp directory). It resets whenever the instance is replaced (a new deploy, a scale event or a cold start), so documents saved there are not durable. Use a host with a persistent volume if you need the data to survive.
- **Losing the key loses the data.** There is no recovery. Back up the key and the `.sqlite3` file (with its `-wal` file, or after a clean shutdown) separately, in different places.
- **Workspaces:** each browser gets a random token in an HttpOnly, SameSite=Lax cookie `verix_ws` (Secure over HTTPS). Only its SHA-256 is stored. Every read, delete and stat is scoped to it, so on a public link one visitor cannot list or open another's documents. Clearing cookies means losing access to that workspace's documents (they stay encrypted on disk), unless you sign in: then they are in your account, or in your organization.
- **Deleting:** `DELETE /api/documents/{id}` removes one document, `DELETE /api/documents` removes every document in your workspace. `GET /api/stats` returns your totals.
- **Unrelated to the Settings page key:** the per-user vision key on the Settings page is a browser-held OpenRouter or NVIDIA key and is never stored on the server.

## API

All endpoints are scoped to your workspace cookie. Errors are fixed strings that never echo what you sent.

| Endpoint | What it does |
|---|---|
| `GET /api/health` | `{"status":"ok"}`, no storage access |
| `POST /api/documents` | Upload a PDF, JPG or PNG (max 15 MB, rejected by `Content-Length` before it is read). **202** `{"id", "processing": "queued"}`; the agent works in the background. 429 when over the upload limit or the server is busy, 409 when the workspace is full. A larger picture is made smaller before reading (JPEG up to 100 megapixels, PNG up to 40); above that it is a 422 |
| `GET /api/documents/{id}` | The live result. Poll it (the UI does, once a second) until `processing` is `done` or `failed`; `events` grows as the agent works |
| `GET /api/documents`, `DELETE /api/documents/{id}`, `GET .../image` | Library list (with `created_at` and the counts), delete, page image |
| `GET /api/documents/{id}/export?format=json\|csv\|pdf` | One document. Read-only: it records nothing |
| `GET /api/documents/{id}/authenticity`, `GET .../authenticity/report`, `GET .../evidence/{name}` | The authenticity report as JSON and as a PDF, and its evidence pictures. 404 for a document read before this check existed |
| `GET .../authenticity/evidence-pack` | A ZIP: the report, the result, the read values, the pictures, the decisions, and the SHA-256 of every file in it |
| `GET /api/authenticity` | The result for every checked document, with number, seller, total and the decision |
| `GET/POST /api/documents/{id}/review`, `POST .../review/request` | A person's decision about the result (accept, reject, ask the seller), kept beside it; sending it to a reviewer |
| `GET/POST/PUT /api/team`, `/api/team/members`, `/api/team/invitation`, `/api/team/space` | The organization, its members and roles, answering an invitation, choosing the workspace |
| `GET /api/audit[?format=csv]`, `GET /api/documents/{id}/audit` | The audit trail; every line carries the hash of the one before it |
| `GET /api/status` | Which of the parts that need setup this server has |
| `GET /api/export?format=json\|csv\|pdf` | Every document in your workspace |
| `GET /api/samples`, `POST /api/samples/{name}` | Generated demo invoices (`clean`, `blurred_total`, `wrong_total`, `missing_total`, `bad_gstin`) run through the same path as an upload (202) |
| `GET /api/stats`, `DELETE /api/documents` | Your totals (`documents, verified, healed, filled, not_recoverable`); delete everything in your workspace |

There are no routes to correct or re-run a field. CSV columns: `document_id, filename, field, status, original_value, final_value, verification, confidence_score, confidence_level, recovery_status, validation_result, source_page, method, evidence`. Cells that start with `=`, `+`, `-`, `@`, tab or CR get a leading `'` so a spreadsheet never runs them as formulas. Derived and history values are labelled in JSON, CSV and PDF. The download is always named `verix-export.*` (library) or `verix-report-<id>.pdf`.

Vision headers (`X-Vision-Provider`, `X-Vision-Key`, `X-Vision-Model`) are validated server-side: a key is 8 to 400 visible ASCII characters without spaces, a model matches `[A-Za-z0-9._:/-]{1,100}`, and a key or model without a provider is a 422. The upload limit is in memory per process, so it resets on restart and is per server instance.

## Settings page: every user brings their own provider and key

Open **Settings** in the app and choose:

- **Use the server's setting**: whatever the operator set with the environment variables above (the default).
- **Off**: no model call; damaged fields are healed by re-reads, the PDF text layer, calculation and history only.
- **OpenRouter (my key)** or **NVIDIA (my key)**: paste your own key and, optionally, a model name.

How it works, and what to tell your users:

- The key is saved in that person's browser only (local storage) and sent as the `X-Vision-Key` header, with `X-Vision-Provider` and optionally `X-Vision-Model`, on that person's own uploads.
- The server uses it for that one job (the key lives only in the job's closure) and never stores or logs it. It is not in the result, the database or the page images. Provider addresses are fixed in the server, so a user cannot point it at another host.
- If the provider rejects a key, runs out of credit, times out or is unreachable, the result shows a warning saying which (never the key). The agent carries on with its other strategies and the field ends `not_recoverable` only if none works.
- Switching provider on the page clears the key and model, so a key is never sent to a different provider.
- Keys on this page are held in the browser, so clearing site data removes them, and they do not follow a user to another device.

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
  --provider nvidia --models nvidia/nemotron-3.5-super-vl-120b-a12b
```

It prints the match rate, "unknown" rate, wrong-answer rate and speed per model. Choose the lowest wrong-answer rate first, then the highest match rate, then price, and set it as `VERIX_VISION_MODEL`. Record the table here:

| Model | Match | Unknown | Wrong | Mean seconds |
|---|---|---|---|---|
| _run the script and fill in_ | | | | |

## Choosing the vision model

Only one vision provider is active at a time. The NVIDIA request format follows NVIDIA's documented chat-completions API; it has not been run against the live service from this workspace, and its default model is untested on blurred digits.

The default model has **not** been tested on blurred digits yet. Compare the candidates with your own key:

```bash
OPENROUTER_API_KEY=... python backend/scripts/compare_vision_models.py \
  --models qwen/qwen4-35b-a3b,moonshotai/kimi-k3.1-pro,google/gemini-4-hydrogen

NVIDIA_API_KEY=... python backend/scripts/compare_vision_models.py \
  --provider nvidia --models nvidia/nemotron-3.5-super-vl-120b-a12b
```

It prints the match rate, "unknown" rate, wrong-answer rate and speed per model. Choose the lowest wrong-answer rate first, then the highest match rate, then price, and set it as `VERIX_VISION_MODEL`. Record the table here:

| Model | Match | Unknown | Wrong | Mean seconds |
|---|---|---|---|---|
| _run the script and fill in_ | | | | |

## Evaluation

`docs/evaluation.md` reports a seeded run of `backend/scripts/evaluate.py` on generated invoices with one known corruption each:
recovery rate, wrong-fill rate and correct refusals, printed by the script from real comparisons with the truth. It is
**synthetic** (one layout, one vendor, Tesseract only, no vision model) and says nothing about real documents.
`cd backend && python scripts/evaluate.py --out report.txt` repeats it (about 80 seconds).

## Tests

```bash
cd backend && python -m pytest -q                                   # about 5 minutes; needs Tesseract
cd frontend && npx tsc -b && npm run lint && npm test && npm run build
```

## Limitations

- Organizations, roles and sign-in are tested with a stand-in for Google, the GST register with a stand-in server, and the e-invoice key with a made-up key: none of them has run against the real service.
- The authenticity check gives evidence, not proof: see `docs/forensics.md` for what it misses and how often it is wrong.
- At most 4 pages of a PDF. Item tables were tried on synthetic invoices only, and a table whose lines do not add up to the invoice is not used. Printed invoices in English only: handwriting and other languages are not supported, and a page with no readable invoice details says so. Real scans are untested.
- The vision providers have never run live from this workspace; the vision strategy is tested with stubs only.
- Jobs run in threads of one process. The live site serves the frontend on Vercel and proxies `/api/` (frontend/nginx.conf) to a free Render service whose documents are kept in Turso (`render.yaml`). On any host whose disk is ephemeral and whose background threads are frozen after the response (Vercel functions), set `VERIX_INLINE_JOBS=1`; otherwise use a long-running process with Turso or a persistent volume.
- A vendor name that contains a street word (Street, Road, St) is rejected as a name; a misread within 0.01 (or 0.50 of a whole-number total) is still accepted.

## Notes

- The shared contract is `shared/document-result.schema.json`, generated from `backend/app/schema.py` (`python backend/scripts/export_schema.py`). Frontend types come from it (`npm run gen:types`).
- Design: `docs/superpowers/specs/2026-12-13-verix-design.md` (historical for the review parts). The current model: `docs/superpowers/plans/2026-12-17-autonomous-healing.md`. Project notes: `CLAUDE.md`.
