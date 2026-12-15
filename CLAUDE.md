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
  `ocr`, `extract`, `confidence` (real signals only, always `estimated`), `config` (rule/required-field env parsing),
  `derived` (`ensure_derived`: per-field `state`, `validations` incl. `failing_fields`, `summary`, `outcome`; pure, run on every read and write),
  `diagnose` (error category + strategy ladder), `suggest` (format/arithmetic suggestions, never final), `recovery` (preprocess, enhance/alt re-OCR, vision; budget `VERIX_RECOVERY_ATTEMPTS`),
  `recovery_log` / `recovery_run` (RecoveryEvents; manual `POST .../recover`), `report` (one report dict behind every export), `pdf_report` (reportlab),
  `pipeline`, `crypto` (AES-256-GCM `Vault`, key loading), `sqlite_backend` (one encrypted `documents` table, scoped by workspace), `db` (`Store` over a `Backend` protocol), `storage` (`make_store`), `vision` (OpenRouter + NVIDIA providers, per-request settings, strict header validation), `limits` (in-memory sliding-window upload limit), `events` (server-built timeline), `review` (human review, never verifies), `export` (JSON/CSV/PDF, formula-safe), `samples` (generated demo invoices, also used by tests), `main` (FastAPI).
- API (all workspace-scoped, fixed-string errors): `GET /api/health`; `POST/GET/DELETE /api/documents`, `GET /api/documents/{id}`, `.../image`, `.../export?format=json|csv|pdf`, `POST .../recover` (optional `{fields:[...]}`; bounded manual Intelligent Recovery: 409 at the run limit or while one is running or the document changed, 429 busy/rate, failure = 500 "Recovery failed. The document was not changed." and nothing stored); `PUT/DELETE /api/documents/{id}/fields/{field}/review`; `GET /api/export?format=json|csv|pdf` (library PDF is built synchronously: ~6 s for 200 documents), `GET /api/stats`; `GET /api/samples`, `POST /api/samples/{name}`. Uploads and samples share one path (`process_bytes`): 15 MB checked by Content-Length first, 20 per 10 min per workspace (`VERIX_UPLOADS_PER_10MIN`) and 60 per 10 min per client IP (`VERIX_UPLOADS_PER_IP_10MIN`; 0 = off; the IP is the last `X-Forwarded-For` entry only when `VERIX_TRUST_PROXY=1`, else the socket peer), at most 200 stored documents per workspace (`VERIX_MAX_DOCS_PER_WORKSPACE`, 409), `VERIX_MAX_OCR_JOBS` parallel OCR jobs (default 2). Pages: decode cap 16 MP, long side downscaled to 4000 px before OCR. `GET .../export` is read-only. `Store.mutate` does every read-modify-write of a result atomically (use it, never get then update). Error bodies are fixed strings, never paths.
- `frontend/src`: React 19 + Vite + TypeScript, hash router (`router.ts`: `#/`, `#/upload`, `#/library`, `#/review`, `#/logs`, `#/reports`, `#/settings`, `#/doc/<id>`). `components/Shell` (sidebar, theme toggle), `TrustRibbon`, `FieldTable`, `ReviewForm`, `SourceOverlay`, `SourceCrop`; `pages/*` one per module; `workspace.tsx` (library, stats and the needs-review documents, capped at 50, shared by the sidebar badge, Overview and the queue); `lib/` pure helpers; `styles/` (tokens incl. dark theme). Fonts are self-hosted IBM Plex. `types.ts` is generated
  from `shared/document-result.schema.json` (`backend/scripts/export_schema.py`, then json2ts); `apitypes.ts` holds the other payload types.
- Statuses vs states: the stored `status` is only `verified` / `recovered_verified` / `needs_review`. The derived `state` adds `recovered`, `pending_verification` (unreviewed suggestion), `human_reviewed`, `rejected`, `not_processed`. A human review (confirmed, corrected, accepted_suggestion, rejected) NEVER changes `status` or `final_value`; its value is checked against the rules (informational) and audited. A validation lists `fields` it covers and `failing_fields` that caused a failure; a per-field validation result is `failed` only for a cause, `passed` only when a confirming check (totals, date, GSTIN, or the invoice-number format for that field) covers it and passes, else `not_checked` (a hint or presence check never makes `passed`). `validated_on` records the date the rules were judged on (set at processing and on recovery; old rows use today), so stored validations do not drift with the clock. A manual recovery run feeds the rules only machine-verified values: a reviewed (corrected, rejected) reading and a reading whose recovery already failed count as unread, and a review saved on any field during the run makes the apply a 409. `apply_run` recomputes `rule_results`. A rejected review is reported as `rejected_reading`, never as the person's updated value.
- UI rule: only server status `verified`/`recovered_verified` is ever green. A human review shows as indigo "Reviewed by you" with the person's value labelled not machine-verified; missing = "Not read". A passed rule check, hint or suggestion check uses the ink tone, not green. A per-field retry is offered only for fields a confirming rule covers (`lib/recovery.ts` `CONFIRMABLE_FIELDS`: subtotal, tax, total, date, gstin).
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

## Configuration (environment)
`VERIX_RULES` (comma list of `totals,gst_rate,date,gstin,required,invoice_number`; default all; a disabled rule is `not_applicable`), `VERIX_REQUIRED_FIELDS` (default `invoice_number,date,total`),
`VERIX_RECOVERY_ATTEMPTS` (initial pipeline, default 3), `VERIX_MANUAL_RECOVERY_ATTEMPTS` (per field per manual run, default 5), `VERIX_MANUAL_RECOVERY_SECONDS` (time limit of a whole manual run, default 45, checked between fields), `VERIX_MAX_RECOVERY_RUNS` (per document, default 3),
`VERIX_RECOVERIES_PER_10MIN` (per workspace, default 30). Upload/storage limits are listed under Layout. See `backend/.env.example`.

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
Two independent reviews were done and their Critical/Important findings fixed; a third whole-branch review's I1-I3 and minors M1, M2, M4, M6, M7, M9 are fixed (atomic review saves, per-IP limit and caps, ASCII-only GSTIN and date input). Storage is SQLite with AES-256-GCM
encryption, scoped per anonymous workspace cookie (replaces the Supabase backend). Hardening and features added: GSTIN check character,
Due Date/Sub Total label fix, 413 before spooling, header validation, rate and concurrency limits, events timeline, field review,
export, samples, health. Intelligent Recovery, explainability and reports (branch `phase2-review-demo`, plan `docs/superpowers/plans/2026-12-16-intelligent-recovery.md`): confidence, evidence, diagnosis, recovery events, suggestions, human accept/reject, JSON/CSV/PDF reports; the 16 required scenarios are `backend/tests/test_scenarios.py`. Backend 702 tests passing. Frontend rebuilt as a premium multi-page app (Overview, Upload, Library, Review queue, Recovery logs, Reports, Settings, Document), light and dark themes; 268 frontend tests passing, oxlint clean, checked in a real browser at 1440 and 390 px.

NOT verified: the OpenRouter and NVIDIA calls have never run live (the build sandbox blocked both
hosts). Run `backend/scripts/compare_vision_models.py` with your own key (`--provider nvidia|openrouter`);
a `!` line in its output means a provider problem (key, credit, format), not an unreadable field.
Default models `qwen/qwen4-35b-a3b` (open-weight) and `nvidia/nemotron-nano-12b-v2-vl` are untested on blurred digits.
The NVIDIA model may be a reasoning model: a `/no_think` system message may be needed.

## Known limitations (intelligent recovery)
Only page 1 of a document is read (reports can be multi-page; source navigation is not). No duplicate-invoice detection (would need decrypting every stored result). Arithmetic suggestions are rarely reachable
(they need the other two amounts verified, which the totals rule only allows when they agree). Rate limits (uploads and recoveries) are in memory per process. PDF text uses core fonts (Windows-1252): other characters
print as `?` in the PDF only. The library PDF is synchronous. Library/Overview counts come from stored summaries, which do not know about pending suggestions.

## Known minors (deferred)
From the T1-T5a review (deferred): the UI does not know the recovery run limit (the button stays enabled and a 409 explains it), the recovered count can include neighbours verified without a re-read (wording), and a vision recovery shows a low OCR-based confidence chip next to "Recovered, verified by rule". The run time limit is checked between fields, so one field already under way may overrun it by up to its own 15 s budget.
From the whole-branch review: M3 (workspace and the three counts are not bound to the ciphertext: put the workspace in the AAD and authenticate or recompute the counts), M5 (plaintext temp upload: 0600 file, 0700 dir, sweep `uploads/` at startup), M8 (no Content-Security-Policy; `frontend/nginx.conf` is unchanged). Earlier: A field verified through another that is later blanked keeps its note; per-field time limit is soft;
a chunked upload without Content-Length is only size-checked after it is spooled; the upload rate limit is
in memory per process (per cookie and per IP; it resets on restart); `consensus()` is built but
not wired into acceptance; a re-read identical to the original shows a "Recovered" badge; one HTTP client per
per-user request.

## Next
Phases 2-4 still need plans: review queue, document library and timeline (2); error injection,
breadth, evaluation dashboard (3); audit, login, per-user server-side keys, retention, progress (4).

## Working style used so far
Brainstorm, then write a plan, then build test-first (watch each test fail), then a fresh independent
review of the whole branch; fix Critical/Important findings with a failing test first, ledger the rest.
