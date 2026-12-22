# VERIX's optional PaddleOCR service. Build with this folder as the context (it is also a complete Hugging Face Space root):
#   docker build -t verix-ocr .   &&   docker run -p 7860:7860 -e OCR_SERVICE_TOKEN=<16+ random characters> verix-ocr
FROM python:3.13-slim

# libgomp1: Paddle's math library; libglib2.0-0 and libgl1: OpenCV (PaddleX installs the full opencv-contrib-python, which
# loads libGL even without a screen; the build failed on 'libGL.so.1' without it). Runs as a normal user (uid 1000, what Hugging Face Spaces expect).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 ocr

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir paddlepaddle==3.2.0 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/ \
    && pip install --no-cache-dir -r requirements.txt
COPY --chown=ocr:ocr . /app/ocr_service

USER ocr
ENV HOME=/home/ocr PYTHONUNBUFFERED=1 PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
# Download the models now, so the service starts fast and needs no internet at run time.
RUN python -c "from ocr_service.engine import PaddleEngine; PaddleEngine()"

EXPOSE 7860
# OCR_SERVICE_TOKEN is required (the service refuses to start without it). Never set OMP_THREAD_LIMIT here: it breaks PaddleOCR.
CMD ["sh", "-c", "exec uvicorn ocr_service.server:create_app --factory --host 0.0.0.0 --port ${PORT:-7860}"]
