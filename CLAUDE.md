# VERIX: project notes for Claude Code

VERIX is an agentic, self-healing document-verification app (invoices first). It extracts fields,
checks them with rules, recovers failures through a bounded chain, verifies against the source,
and reports evidence.

## The rule that must hold everywhere
VERIX must not invent a missing value or silently replace uncertain information. If it cannot
verify a value it marks it `needs_review`. A field is `verified` only when a confirming rule passes
(totals, date, GSTIN format); fields with no rule (invoice number, customer name) need OCR
confidence >= 0.85 and no conflict. A recovered value must be re-read from the source region AND
confirmed by a rule. Arithmetic alone is never a final value. The GST-rate check is a plausibility
hint only; it never verifies a field.

## Layout
- `backend/app`: `schema` (pydantic contract), `money`, `rules`, `loader` (page 1 only, size caps),
  `ocr`, `extract`, `confidence`, `recovery` (enhance re-OCR, alt OCR, vision; budget 3 attempts / 15 s),
  `pipeline`, `crypto` (AES-256-GCM `Vault`, key loading), `sqlite_backend` (one encrypted `documents` table, scoped by workspace), `db` (`Store` over a `Backend` protocol), `storage` (`make_store`), `vision` (OpenRouter + NVIDIA providers, per-request settings), `main` (FastAPI).
- `frontend/src`: React 19 + Vite + TypeScript. Pages: Upload, Results, Settings. `types.ts` is generated
  from `shared/document-result.schema.json` (`backend/scripts/export_schema.py`, then json2ts).
- `docs/superpowers/specs` and `docs/superpowers/plans`: the approved design (Phases 1-4) and the Phase 1 plan.

## Run and test
```
cd backend && pip install -r requirements.txt && pytest -q          # needs Tesseract installed
cd frontend && npm install && npm test && npm run build
cd backend && cp -n .env.example .env   # set VERIX_ENCRYPTION_KEY (and any vision key)
cd backend && set -a && . ./.env && set +a
uvicorn app.main:create_app --factory --port 8000                    # run from backend/
cd frontend && npm run dev                                           # proxies /api to :8000
```

## Keys and providers (security rules)
- Keys live only in environment variables or the user's browser. Never commit, log, echo or store a key.
  `backend/.env` is git-ignored. Never disable TLS verification.
- Storage is SQLite (`VERIX_DB_PATH`, default `<data dir>/verix.sqlite3`). filename, result and page image are
  AES-256-GCM encrypted (AAD = `documents:<column>:<id>`). The key comes from `VERIX_ENCRYPTION_KEY` (urlsafe base64,
  32 bytes) or, when unset and `VERIX_REQUIRE_KEY` is not `1`, from `<data dir>/verix.key` (mode 0600). Never log, echo
  or commit a key; errors to the client are fixed strings (503 "Storage is unavailable..."). Losing the key loses the data.
- Isolation: the HttpOnly cookie `verix_ws` holds a random token; only its SHA-256 is stored and every Store call is
  scoped to it. Never add a Store query that skips the workspace. All SQL uses parameters, never string formatting.
- The temporary upload is plaintext for the seconds OCR needs it, then deleted in `finally`. `VERIX_DATA_DIR` also holds the database.
- Vision is optional. `VERIX_VISION_PROVIDER=openrouter|nvidia|none` with `OPENROUTER_API_KEY` /
  `NVIDIA_API_KEY`, model via `VERIX_VISION_MODEL`.
- Per-user keys: the Settings page keeps a key in the browser and sends it as `X-Vision-Provider`,
  `X-Vision-Key`, `X-Vision-Model` with that user's uploads. The server uses it for that request only.
  Provider URLs are fixed (no SSRF). Server-side per-user key storage waits for login (Phase 4).

## Status
Phase 1 (core engine, API, minimal UI) is complete, plus the NVIDIA provider and the Settings page.
Two independent reviews were done and their Critical/Important findings fixed. Storage is SQLite with AES-256-GCM
encryption, scoped per anonymous workspace cookie (replaces the Supabase backend). Backend 247 tests passing.

NOT verified: the OpenRouter and NVIDIA calls have never run live (the build sandbox blocked both
hosts). Run `backend/scripts/compare_vision_models.py` with your own key (`--provider nvidia|openrouter`);
a `!` line in its output means a provider problem (key, credit, format), not an unreadable field.
Default models `qwen/qwen4-35b-a3b` (open-weight) and `nvidia/nemotron-nano-12b-v2-vl` are untested on blurred digits.
The NVIDIA model may be a reasoning model: a `/no_think` system message may be needed.

## Known minors (deferred)
Label matching takes the first occurrence (a Due Date can stand in for the invoice date); a field
verified through another that is later blanked keeps its note; per-field time limit is soft;
the 15 MB check runs after the body is spooled; `consensus()` is built but not wired into acceptance;
a re-read identical to the original shows a "Recovered" badge; the server accepts keys with
spaces or non-ASCII that the browser blocks; one HTTP client per per-user request;
a key header without a provider header is ignored.

## Next
Phases 2-4 still need plans: review queue, document library and timeline (2); error injection,
breadth, evaluation dashboard (3); audit, login, per-user server-side keys, retention, progress (4).

## Working style used so far
Brainstorm, then write a plan, then build test-first (watch each test fail), then a fresh independent
review of the whole branch; fix Critical/Important findings with a failing test first, ledger the rest.
