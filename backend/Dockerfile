FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AI_RESEARCH_DESK_DATA_DIR=/app/data \
    DEBUG=false \
    USE_OS_KEYRING=false

WORKDIR /app

COPY requirements-linux-cpu.lock .
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu --require-hashes -r requirements-linux-cpu.lock

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini .
COPY .env.example .

RUN groupadd --system appuser && useradd --system --gid appuser --home-dir /app appuser \
    && mkdir -p /app/data/uploads \
    && chown -R appuser:appuser /app/data

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/api/health', timeout=3)" || exit 1

CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
