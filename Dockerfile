# Kairoz HR Management — production image (AWS ECS Fargate, linux/arm64 or amd64).
# Build:  docker build -t hr-management .
# Run:    docker run -p 8000:8000 --env-file .env hr-management
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip wheel --wheel-dir /wheels ".[aws,postgres]"

# Node.js runs candidates' JavaScript interview answers in the sandbox (code-runner sidecar).
FROM node:22-bookworm-slim AS node

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HRM_ENVIRONMENT=production HRM_DATA_DIR=/tmp/hrm PORT=8000 WEB_CONCURRENCY=2
RUN useradd --create-home --uid 10001 app
# Tesseract reads scanned resumes and photos (OCR, English); libstdc++ is needed by Node.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=build /wheels /wheels
RUN pip install --no-index --find-links=/wheels hr-management[aws,postgres] && rm -rf /wheels
# Face check-in models (~39 MB, SHA-256 checked) baked into the image, so tasks never download at run time.
ENV HRM_FACE_MODEL_DIR=/opt/hrm/models HRM_FACE_AUTO_DOWNLOAD=false
# Camera-monitoring files (MediaPipe, pinned) are self-hosted too, so assessments never depend on a CDN.
ENV HRM_PROCTOR_ASSET_DIR=/opt/hrm/proctor
RUN HRM_DATA_DIR=/tmp/build-data python -m hr_management download-face-models \
    && HRM_DATA_DIR=/tmp/build-data python -m hr_management download-proctor-assets \
    && rm -rf /tmp/build-data && chmod -R a+rX /opt/hrm
USER app
WORKDIR /home/app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=4)" || exit 1
# Schema creation/upgrades are idempotent and run in create_app(); several tasks starting together is safe.
CMD ["sh", "-c", "uvicorn hr_management.web:create_app --factory --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY} --proxy-headers --forwarded-allow-ips='*'"]
