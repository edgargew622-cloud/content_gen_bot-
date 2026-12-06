# ── Build stage ──────────────────────────────────────────────────────── #
FROM python:3.12-slim AS builder
WORKDIR /app
COPY requirements.txt .
RUN python -m venv /opt/content-bot \
    && /opt/content-bot/bin/pip install --no-cache-dir -r requirements.txt

# ── Runtime stage ────────────────────────────────────────────────────── #
FROM python:3.12-slim AS runtime
WORKDIR /app

# Create non-root user
RUN groupadd -r bot && useradd -r -g bot -m bot \
    && install -d -o bot -g bot /app/data

COPY --from=builder /opt/content-bot /opt/content-bot
COPY *.py alembic.ini ./
COPY alembic/ ./alembic/
COPY generator/ ./generator/
COPY handlers/ ./handlers/
COPY prompts/ ./prompts/
COPY templates/ ./templates/

USER bot

ENV PATH="/opt/content-bot/bin:${PATH}"
ENV PYTHONUNBUFFERED=1

# Health check
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python3 -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('HEALTH_PORT', '8080') + '/health')"

CMD ["python3", "main.py"]
