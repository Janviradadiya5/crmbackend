# ╔══════════════════════════════════════════════════════════════════════╗
# ║  CRM SaaS Backend — Multi-stage Dockerfile                          ║
# ║  Stage 1 (builder): Install deps in an isolated layer               ║
# ║  Stage 2 (runtime): Minimal image with non-root user                ║
# ╚══════════════════════════════════════════════════════════════════════╝

# ── Stage 1: Builder ──────────────────────────────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /app

# System build dependencies (only needed at build time)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python packages
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# ── Stage 2: Runtime ──────────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

WORKDIR /app

# Runtime system dependencies only
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy installed Python packages from builder (no GCC in final image)
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application source code
# The .dockerignore file excludes: .env, .git, __pycache__, venv, .pytest_cache
# Tests are included so they can be run inside the container.
COPY . .

# Security: run as non-root user
RUN groupadd -r appuser && useradd -r -g appuser appuser && \
    chown -R appuser:appuser /app

USER appuser

# FastAPI port
EXPOSE 8000

# Liveness check — matches /healthz route in main.py
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/healthz || exit 1

# Default command for production.
# The docker-compose.yml "backend" service overrides this to run migrations first:
#   sh -c "alembic upgrade head && uvicorn app.main:app ..."
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
