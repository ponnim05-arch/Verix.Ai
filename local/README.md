# Run VERIX on one machine (Windows laptop with Docker Desktop)

Three containers on one computer: the VERIX backend, the PaddleOCR service (a second OCR engine that reads blurred and
compressed invoices better than the built-in Tesseract) and the web page. Documents and invoice images stay on this machine.
Plain http, for use on this computer (or your home network). Do NOT put it on the internet as it is.

Tried end to end with Docker on Linux (x86_64), 2026-12-22: the images build from scratch (about 3 minutes on a fast
connection), `docker compose up` comes up, an upload through the web page is read with both engines, and documents survive
`down` / `up`. NOT tried on Windows. If something fails, copy the error text and send it back.

## What you need
- Windows 10/11 with **Docker Desktop** running (the WSL 2 engine, which is the default).
- About 4 GB of free memory for the containers (the OCR container peaked at about 2 GB in testing) (Docker Desktop normally gets half the laptop's RAM: 8 GB of 16 GB is plenty)
  and about 8 GB of free disk (the images are about 4 GB).
- Internet for the first build (it downloads the OCR engine and its models).

## Steps
1. **Get the code.** Install Git, then in PowerShell: `git clone https://github.com/<owner>/verix.ai` (or use GitHub's
   Code -> Download ZIP and unzip it). Open PowerShell in the `verix.ai\local` folder.
2. **Make the two secrets** (Docker does the work, nothing else to install):
   ```powershell
   Copy-Item .env.example .env
   docker run --rm python:3.13-slim python -c "import secrets;print(secrets.token_urlsafe(32))"
   docker run --rm python:3.13-slim python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
   notepad .env
   ```
   Paste the first line after `OCR_SERVICE_TOKEN=` and the second after `VERIX_ENCRYPTION_KEY=`, save, close.
   **Keep a copy of the encryption key somewhere safe**: with a different key the stored documents cannot be read.
   Never share `.env` and never commit it.
3. **Build and start** (the first time takes a while: a few minutes to perhaps 20 on a slow connection):
   ```powershell
   docker compose up --build
   ```
   Wait until the log settles (the OCR service reports healthy, then the backend and web start).
4. **Open http://localhost:8080** in a browser and upload an invoice.
5. **Check that the second engine is used:** in a second PowerShell window in the same folder,
   `docker compose logs ocr` should show `POST /ocr ... 200` after each upload. If the OCR service is down, the document
   gets the warning "The second OCR service did not answer, so only the built-in OCR was used." and VERIX carries on.

## Every day
- Stop: press Ctrl+C in the window, or `docker compose down` (your documents are kept in a Docker volume).
- Start again: `docker compose up` (add `--build` only after you update the code with `git pull`).
- Delete everything including the documents: `docker compose down -v`.

## If something goes wrong
- The `ocr` container is "unhealthy" or the build fails: `docker compose logs ocr`, and send me the last 30 lines.
- Out of memory: Docker Desktop -> Settings -> Resources -> give it at least 6 GB.
- Port 8080 is taken: change `"127.0.0.1:8080:80"` in `docker-compose.yml` to another number such as `8081`.

## Use it from another computer on the same home network
Change `"127.0.0.1:8080:80"` to `"8080:80"` in `docker-compose.yml`, run `docker compose up -d`, and allow the port in Windows
Firewall when asked. Others then open `http://<this laptop's address>:8080`. Everyone on that network can upload and read
documents, over plain http; do not do this on a shared or public network.

## Try the business report branch next to the finished version
The branch `business-insights` runs from its own folder on its own port, so the finished version is not touched:
1. In your project folder: `git fetch`, then `git worktree add ../verix-business business-insights`
2. Copy your settings: `copy local\.env ..\verix-business\local\.env`
3. In `verix-business\local\docker-compose.yml` change `127.0.0.1:8080:80` to `127.0.0.1:8081:80`
4. In `verix-business\local`: `docker compose -p verix-business up -d --build`, then open http://localhost:8081

**To get a newer version** (downloaded as a ZIP): unpack it, copy your old `local\.env` into the new `local` folder (the same key
opens your saved invoices), then run step 4 again with the same name `verix-business`. Your invoices stay in the Docker volume.

Google sign-in is optional and free. In the Google Cloud console create an OAuth client of type "Web application" with the
redirect address `http://localhost:8081/api/session/google/callback`, then add to `local\.env`:
`VERIX_GOOGLE_CLIENT_ID=...`, `VERIX_GOOGLE_CLIENT_SECRET=...` and `VERIX_PUBLIC_URL=http://localhost:8081`.

## Good to know
- It is a separate copy of VERIX: its own documents, its own encryption key, no connection to the Vercel/Render site.
- The documents are encrypted in the volume, but the key sits in `.env` on the same laptop, so this protects against the data
  being copied without `.env`, not against someone with full access to the laptop.
- Optional vision model: uncomment the vision lines in `docker-compose.yml` and put your own key in `.env`.
