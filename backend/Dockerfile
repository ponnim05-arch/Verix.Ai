FROM python:3.13-slim

# Tesseract is the OCR engine VERIX needs; libglib is required by opencv-headless.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 verix \
    && mkdir /data && chown verix /data

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

# The platform's proxy appends the client address to X-Forwarded-For; the per-IP upload limit relies on it.
ENV VERIX_DATA_DIR=/data PYTHONUNBUFFERED=1 VERIX_TRUST_PROXY=1
# Starts as root only to give the user the mounted /data volume (a platform disk can be mounted root-owned),
# then runs the app as the unprivileged user. The platform sets PORT; the default keeps `docker run -p 8000:8000` working.
CMD ["sh", "-c", "chown verix /data && exec setpriv --reuid=10001 --regid=10001 --clear-groups uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
