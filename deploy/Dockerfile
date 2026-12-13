FROM node:22-bookworm-slim AS web
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src/InstallationTable.tsx frontend/src/InstallationTable.test.tsx \
    frontend/src/Registry.tsx frontend/src/api.generated.ts frontend/src/main.tsx \
    frontend/src/registry.css ./src/
RUN npm run build

FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv

WORKDIR /app/backend
ENV REGISTRY_WEB_ROOT=/app/backend
COPY backend/pyproject.toml backend/uv.lock backend/README.md ./
COPY backend/src/ src/
# The lock includes a local Workbench dependency used only by contract tests.
RUN uv sync --frozen --no-dev --no-editable

COPY backend/alembic.ini ./
COPY backend/migrations/ migrations/
COPY --from=web /frontend/dist/ /app/frontend/dist/

CMD ["/bin/sh", "-ec", ".venv/bin/alembic upgrade head; exec .venv/bin/uvicorn lza_registry.main:app --host 0.0.0.0 --port 8081"]
