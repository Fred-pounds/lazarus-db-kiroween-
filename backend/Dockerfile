# Build from the repository root:  docker build -f backend/Dockerfile .
FROM node:20-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# vite.config.ts writes to ../backend/static
RUN mkdir -p /build/backend && npm run build

FROM python:3.11-slim AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*
# Layout mirrors the repository: engine code locates fixtures/ and replays/ relative to backend/.
WORKDIR /srv/lazarus-db/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/lazarus ./lazarus
COPY --from=frontend /build/backend/static ./static
COPY fixtures /srv/lazarus-db/fixtures
COPY replays /srv/lazarus-db/replays
RUN useradd --uid 1000 --no-create-home --shell /bin/false appuser \
    && mkdir -p /data/jobs && chown -R appuser:appuser /data/jobs
USER appuser
ENV JOBS_ROOT=/data/jobs PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=6 CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "lazarus.main:app", "--host", "0.0.0.0", "--port", "8000"]
