FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev curl && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# app code + Alembic migrations (startup runs `alembic upgrade head`)
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini .
COPY frontend ../frontend

# SQLite DB + uploaded images live here; mount a volume at /data to persist them
RUN mkdir -p /data
ENV DATABASE_URL=sqlite:////data/gop.db \
    UPLOAD_DIR=/data/uploads

# Free PaaS hosts (Render, HF Spaces, Koyeb, ...) inject PORT; default 8000.
ENV PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD curl -fsS http://localhost:${PORT}/api/health || exit 1

# shell form so ${PORT} expands at runtime
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
