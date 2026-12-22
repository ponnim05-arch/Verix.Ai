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

The Dockerfile has NOT been built on the machine this was written on (no Docker daemon there): its pip and model steps were
run by hand in a plain virtualenv, and the service was run and measured that way.

## Deploy on a Hugging Face Space (free CPU tier, not verified)

1. Create a Space with the Docker SDK, set it to **private** if you can, and push the contents of this folder to it (the
   `README.md` header above is what the Space reads).
2. In the Space's settings add a secret `OCR_SERVICE_TOKEN`.
3. In VERIX (for example in Render's environment) set `VERIX_OCR_SERVICE_URL` to the Space's address (https) and
   `VERIX_OCR_SERVICE_TOKEN` to the same secret. Leave both unset to switch the second engine off.

Check the Space's current memory, sleep and rate limits yourself; they are not verified here. A sleeping Space needs a cold
start, so the first upload after a pause is slower (VERIX falls back to Tesseract if the service does not answer in time:
`VERIX_OCR_SERVICE_TIMEOUT`, 1 to 120 seconds, default 30).

## Notes
- Images are shrunk to 1500 px on the long side before reading (PaddleOCR garbled a 2339 px page); boxes are mapped back.
- Do not set `OMP_THREAD_LIMIT`: with it, PaddleOCR's recogniser returns garbage characters. (VERIX sets it for Tesseract;
  this service must not carry it.)
- One read at a time; a second request while one runs gets `429`.
- Your invoice images are sent to wherever you host this. Host it yourself, over HTTPS, with a private secret.
