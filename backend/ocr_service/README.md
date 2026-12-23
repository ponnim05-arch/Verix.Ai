---
title: VERIX OCR
sdk: docker
app_port: 7860
pinned: false
---

# VERIX OCR service (PaddleOCR)

An optional second OCR engine for VERIX. VERIX itself stays on Tesseract and runs fine on a small host; this service runs
PaddleOCR where there is memory for it (about 2 to 3 GB). On blurred and JPEG copies of a test invoice it read 24 of 30 fields
exactly against Tesseract's 17, with fewer wrong values (see `docs/evaluation.md`).

It does one thing: `POST /ocr` with the raw image bytes returns `{"width", "height", "words": [{"text", "conf", "bbox"}]}`.
Nothing is stored or logged about the image. `GET /health` answers `{"status": "ok"}`.

## Run it

```bash
docker build -t verix-ocr .
docker run -p 7860:7860 -e OCR_SERVICE_TOKEN="$(python -c 'import secrets;print(secrets.token_urlsafe(32))')" verix-ocr
```

`OCR_SERVICE_TOKEN` (16 or more characters) is required: the service refuses to start without it, and every `/ocr` request must
send it as `Authorization: Bearer <token>`. Keep it secret; never commit it.

The Dockerfile builds and runs on Linux x86_64 (checked with Docker, 2026-12-22; peak memory about 2 GB while reading).
It has NOT been deployed to Hugging Face or Cloud Run.

## The small engine: RapidOCR (`Dockerfile.rapid`)

The same PP-OCR family run on ONNX Runtime, for a host with only 512 MB (Render's free plan). `OCR_ENGINE=rapid` selects it
(`Dockerfile.rapid` sets that); the HTTP contract and the secret are the same as above.

```bash
docker build -f Dockerfile.rapid -t verix-ocr-rapid .
docker run -p 7860:7860 -e OCR_SERVICE_TOKEN=<16+ random characters> verix-ocr-rapid
```

Measured in a container limited to 512 MB and 0.1 CPU (2026-12-23): ready in about 16 s, peak memory 417 MB, an ordinary
invoice page 27 to 33 s, pages packed with text 2.5 to 5 minutes. **VERIX's default wait of 30 s is too short for this: set
`VERIX_OCR_SERVICE_TIMEOUT=120`.** A page that takes longer than that falls back to Tesseract with a warning.

### On Render

The repository's `render.yaml` defines this service (`verix-ocr`, free plan), generates `OCR_SERVICE_TOKEN` and hands it to
the backend, and sets `VERIX_OCR_SERVICE_TIMEOUT=120`. One thing is set by hand on the backend service:
`VERIX_OCR_SERVICE_URL`, the https address Render gave `verix-ocr`. Remove it to switch the second engine off.

Free services sleep when idle and share the account's free instance hours; the first upload after a pause may fall back.

## Deploy on a Hugging Face Space (needs a paid Hugging Face plan)

Hugging Face's docs (checked 2026-12-22) say Docker Spaces run on compute and need a paid plan to create (PRO for a personal
account). The default CPU Basic hardware (2 vCPU, 16 GB) has no hourly cost once you have that plan, and it sleeps when idle.

1. Create a Space (huggingface.co/new-space): SDK **Docker**, hardware **CPU Basic**, visibility **Public** or **Protected**.
   Not Private: as I understand it (not verified), calling a private Space needs a Hugging Face token in the
   `Authorization` header, which is the header this service uses for its own secret. The secret is what protects the service; the source holds no secrets.
2. Push the contents of this folder to the Space's git repository (the `README.md` header above is what the Space reads).
3. Space Settings, "Variables and secrets": add a **secret** `OCR_SERVICE_TOKEN` (16+ random characters).
4. Wait for the build (Logs tab): it downloads Paddle and the models, several minutes. Open `https://<owner>-<space>.hf.space/health`.
5. In VERIX (Render's environment) set `VERIX_OCR_SERVICE_URL` to that address and `VERIX_OCR_SERVICE_TOKEN` to the same secret.

A sleeping Space needs a cold start, so the first upload after a pause may fall back to Tesseract (VERIX waits at most
`VERIX_OCR_SERVICE_TIMEOUT`, 1 to 120 seconds, default 30, then carries on without the service).

## Deploy on Google Cloud Run (free tier; the commands are not yet tried end to end)

Cloud Run's free tier (checked 2026-12-22, request-based billing, shared per billing account): 180,000 vCPU-seconds, 360,000
GiB-seconds and 2 million requests a month. It needs a Google billing account. In Cloud Shell (console.cloud.google.com):

```bash
gcloud config set project <PROJECT_ID>
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
git clone https://github.com/<owner>/verix.ai && cd verix.ai/backend/ocr_service

# the secret VERIX and the service share (never printed here, never committed)
python3 -c "import secrets;print(secrets.token_urlsafe(32),end='')" | gcloud secrets create ocr-service-token --data-file=-
PROJECT_NUMBER=$(gcloud projects describe "$(gcloud config get-value project)" --format='value(projectNumber)')
gcloud secrets add-iam-policy-binding ocr-service-token \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" --role=roles/secretmanager.secretAccessor

gcloud run deploy verix-ocr --source . --region us-central1 --memory 4Gi --cpu 2 --concurrency 1 \
  --min-instances 0 --max-instances 1 --timeout 120 --allow-unauthenticated \
  --update-secrets=OCR_SERVICE_TOKEN=ocr-service-token:latest
```

`--allow-unauthenticated` is needed because the service checks its own bearer secret (Cloud Run's own login would use the same
`Authorization` header). `--max-instances 1` caps the memory and the spend. Then set `VERIX_OCR_SERVICE_URL` to the printed
service URL and `VERIX_OCR_SERVICE_TOKEN` to `gcloud secrets versions access latest --secret=ocr-service-token`; consider
`VERIX_OCR_SERVICE_TIMEOUT=60` for the cold start.

## Notes
- Images are shrunk to 1500 px on the long side before reading (PaddleOCR garbled a 2339 px page); boxes are mapped back.
- Do not set `OMP_THREAD_LIMIT`: with it, PaddleOCR's recogniser returns garbage characters. (VERIX sets it for Tesseract;
  this service must not carry it.)
- One read at a time; another request waits for its turn (25 s), then gets `429` and VERIX falls back to Tesseract.
- Your invoice images are sent to wherever you host this. Host it yourself, over HTTPS, with a private secret.
