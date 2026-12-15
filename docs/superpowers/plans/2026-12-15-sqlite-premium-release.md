# VERIX: SQLite + encryption + premium UI + public deploy (Step 0 and Phase 2, scoped)

Owner instruction (2026-12-15): use SQLite only (supersedes Supabase), open-source vision models, premium
and easy-to-navigate UI, encrypt stored data, deploy to Vercel and return the public link.
Branch: `phase2-review-demo` (from `phase1-core-engine`).

## Rulings (each: decision, why, cost if wrong)
1. Storage is SQLite (stdlib `sqlite3`, WAL). Supabase code, migration and script are removed (history keeps them). Cost: none, the owner asked.
2. Encryption at rest: AES-256-GCM (`cryptography`), fresh random nonce per value, AAD = `table:column:id`. Encrypted: filename, result JSON, page image. Plaintext: id, workspace hash, created_at, three counts (needed for the library and stats). Key from `VERIX_ENCRYPTION_KEY` (urlsafe base64, 32 bytes). If unset and `VERIX_REQUIRE_KEY` is not `1`, a key file `<data>/verix.key` (mode 0600) is created once. Losing the key makes the data unrecoverable: documented. Cost: counts and ids are visible to someone holding the file.
3. Temporary upload file is plaintext for the few seconds Tesseract needs it, then deleted in `finally`. Said plainly in the docs.
4. Workspace isolation: HttpOnly, SameSite=Lax cookie `verix_ws` holding a random token; the DB stores only sha256(token). Every read/write is scoped to it, so on a public link one visitor cannot list or open another's documents. Cost: clearing cookies loses access to that workspace's documents (they stay encrypted on disk). Real accounts stay Phase 4.
5. A human review never turns a field green. Status stays `needs_review` (final_value None); an additive optional `review` object `{decision: confirmed|corrected, value, note, at}` records the human decision and the UI shows it as "Reviewed by you", never "Verified".
6. Timeline: `events` list inside the stored result JSON (append-only), shown on the Recovery Logs page.
7. Open-source vision defaults: OpenRouter `qwen/qwen4-35b-a3b` (open-weight, image input, reasoning can be `none`), NVIDIA `nvidia/nemotron-nano-12b-v2-vl`. Keys stay in the user's browser.
8. Hosting: Vercel serves the static frontend and rewrites `/api/*` to the backend. The backend needs Tesseract and a persistent disk for SQLite, which Vercel Functions do not provide, so it runs elsewhere (owner decides; cost). No SSRF: the rewrite target is fixed in `vercel.json`.
9. Not in this release (deferred, listed in the final report): Phase 3 breadth (line items, batch, receipts), Phase 4 login/audit/SSE, `consensus()` wiring.

## Tasks
A. Storage: `app/crypto.py`, `app/sqlite_backend.py`, `Store` scoped by workspace + delete, `make_store`, remove Supabase, cookie middleware, tests, `.env.example`, README/CLAUDE.md.
B. Hardening: GSTIN checksum (mod-36), label matching (skip Due Date for date, Sub Total vs Total), 15 MB limit before spooling, server-side key/provider validation (422), security headers, per-workspace upload rate limit.
C. Features: review endpoint (`PUT /api/documents/{id}/fields/{field}/review`), events, `GET /api/stats`, `GET /api/documents/{id}/export` (JSON/CSV) and library export, `DELETE` document and workspace, `GET /api/samples` + `POST /api/samples/{name}` (generated invoices, optional error injection).
D. Frontend: premium shell (sidebar nav, dark/light), pages Overview, Upload, Library, Review queue, Recovery Logs, Reports, Settings, Results detail with click-to-source and before/after.
E. Deploy: frontend to Vercel, backend host, end-to-end check with Playwright against the live URL.
F. Independent whole-branch review (security: key leak, upload, SQLi, image endpoint, workspace isolation, core rule).

## Definition of done
Backend and frontend suites green, `npm run build` clean, browser run against the real API, review done, ledger lists rulings, deferred minors and not-verified items with exact commands.
