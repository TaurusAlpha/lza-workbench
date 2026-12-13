FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv

WORKDIR /app
ENV REGISTRY_WEB_ROOT=/app
COPY pyproject.toml uv.lock README.md ./
COPY src/ src/
# The lock includes a local Workbench dependency used only by contract tests.
RUN uv sync --frozen --no-dev --no-editable

COPY alembic.ini ./
COPY migrations/ migrations/
COPY --from=web /web/dist/ web/dist/

CMD ["/bin/sh", "-ec", ".venv/bin/alembic upgrade head; exec .venv/bin/uvicorn lza_registry.main:app --host 0.0.0.0 --port 8081"]
