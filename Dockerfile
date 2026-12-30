FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    SHELF_MODEL_CACHE=/app/models SHELF_STORAGE_DIR=/app/storage HF_HUB_DISABLE_TELEMETRY=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY shelf ./shelf
COPY db ./db
RUN pip install ".[web,ml]"

# Bake the embedding model into the image so the first upload is not a download.
RUN python -c "from shelf.reco.embed import FastEmbedder; FastEmbedder().embed(['warm up'])"

# Uploaded ebooks live in /app/storage: mount a Railway volume there so they survive deploys.
# (Runs as root because Railway volumes are mounted root-owned.)
RUN mkdir -p /app/storage /app/data

CMD ["sh", "-c", "shelf init && exec uvicorn shelf.web.app:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
