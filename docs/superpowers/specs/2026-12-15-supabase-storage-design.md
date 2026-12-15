# Move VERIX storage from SQLite to Supabase

## Intent
Results and page images live in Supabase instead of a local SQLite file and a `data/pages` folder. The reason (my reading, accepted by the user): one durable place that survives a redeploy and that Phases 2-4 (library, review queue, login) can grow on.

## Goals
- `Store` in `backend/app/db.py` keeps the same methods and the HTTP API does not change.
- Results are saved in Postgres; page PNGs are saved in a private storage bucket.
- No key is committed, logged, echoed or sent to the browser.
- Tests stay fast and offline; one live check runs against Supabase at the end.

## Non-goals
- No login, per-user data or per-user keys (Phase 4).
- No change to OCR, rules, recovery, vision providers or the frontend.
- No migration of existing SQLite data (the app has only ever run on fixtures).

## Anti-goals
- A page image reachable by a public link.
- A service key in the browser, the repo, a log line or an error message.
- Tests that write to the live project.

## Constraints
- Use the existing active project "ponnim05-arch's Project" (ap-south-1) with a separate `verix` schema. Do not touch "Resume-Analyser". Do not create a new project (cost).
- Backend-only access with a service key from `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` environment variables.
- Row-Level Security on with no public policies; the `verix` schema is not exposed through the public API.

## Approaches considered
1. **supabase-py (REST + Storage client), chosen.** One client covers table and bucket; matches how Supabase documents Python use; least new code.
2. psycopg straight to Postgres plus the Storage REST API. Fewer abstractions on the table side but two client styles and a database password to manage. Rejected as more to configure for no gain.
3. Keep SQLite and only move images. Does not meet the request.

## Design
- Table `verix.documents(id text primary key, filename text, created_at timestamptz default now(), result jsonb, verified int, recovered int, needs_review int)`. The counts are written at save time so `list()` needs no JSON parsing.
- Private bucket `pages`, object `<id>.png`. The image route downloads the bytes and returns them; no signed or public URL leaves the server.
- `Store(client)` keeps `save`, `get`, `list`; `image_path` becomes `image_bytes`. The id pattern check stays so an id can never form a path.
- `create_app` builds the real client from the environment and fails at startup with a plain message if either variable is missing. Tests inject a fake.
- Errors from Supabase become a 503 "storage unavailable" with no key or URL in the text.
- Order of save: image first, then row; if the row fails, delete the image so nothing is orphaned.

## Left to the builder
Schema exposure setting, exact fake design, README/CLAUDE.md/.env.example updates, and how the live check cleans up its test row and object.
