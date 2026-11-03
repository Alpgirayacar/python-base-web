# Multi-stage build: CI builds --target test first (unit tests), then --target production.
FROM python:3.14-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
# Dependency files first: the slow `uv sync` layer is cached until they change.
COPY pyproject.toml uv.lock ./

FROM base AS test
RUN uv sync --frozen --no-install-project
COPY . .
RUN uv sync --frozen
# Unit tests only; integration tests run in scripts/check against a throwaway PostgreSQL.
ENTRYPOINT ["uv", "run", "--frozen", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not integration"]

FROM base AS production
RUN uv sync --frozen --no-dev --no-install-project
COPY app/ ./app/
COPY migrations/ ./migrations/
COPY alembic.ini ./
# The uploads folder belongs to the app user: a named volume mounted here inherits the owner.
RUN uv sync --frozen --no-dev \
    && useradd --system --uid 10001 --no-create-home appuser \
    && mkdir -p /data/files \
    && chown appuser /data/files
USER appuser
EXPOSE 8000
# Migrations are NOT run here: the compose `migrate` service runs `alembic upgrade head` first.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
