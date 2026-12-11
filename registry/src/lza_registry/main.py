"""FastAPI startup and liveness for the standalone registry."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from lza_registry.api import router
from lza_registry.auth import load_admin_token
from lza_registry.db import registry_engine
from lza_registry.schemas import HealthResponse


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.admin_token = load_admin_token()
    engine = registry_engine()
    app.state.engine = engine
    try:
        yield
    finally:
        engine.dispose()


app = FastAPI(title="LZA Registry", lifespan=lifespan)
app.include_router(router)


@app.get("/", include_in_schema=False)
def registry_home() -> RedirectResponse:
    return RedirectResponse("docs")


@app.get("/healthz", operation_id="getHealth")
def health() -> HealthResponse:
    return HealthResponse()
