# syntax=docker/dockerfile:1
FROM python:3.13-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    HOME=/home/app \
    CREWAI_STORAGE_DIR=/app/output/.crewai \
    KESTREL_DATA_DIR=/app/output

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN useradd --create-home --uid 10001 app
WORKDIR /app

# 1) dependencies first (cached unless pyproject/uv.lock change)
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --no-dev --no-install-project

# 2) application code
COPY src ./src
COPY knowledge ./knowledge
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN uv sync --no-dev && chmod +x /usr/local/bin/docker-entrypoint.sh \
    && mkdir -p /app/output && chown -R app:app /app/output

# Render injects PORT (default 10000); locally it falls back to 8000.
EXPOSE 8000
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["sh", "-c", "exec uvicorn financial_researcher.server:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
