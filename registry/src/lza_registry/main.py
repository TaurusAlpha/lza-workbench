"""FastAPI startup, request validation errors, and liveness for the registry."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse

from lza_registry.api import router
from lza_registry.auth import load_admin_token
from lza_registry.db import registry_engine
from lza_registry.schemas import HealthResponse


def snapshot_stale_after() -> timedelta:
    try:
        hours = float(os.environ.get("REGISTRY_SNAPSHOT_STALE_HOURS", "24"))
        threshold = timedelta(hours=hours)
        if threshold > timedelta(0):
            return threshold
    except (ValueError, OverflowError):
        pass
    raise RuntimeError("REGISTRY_SNAPSHOT_STALE_HOURS must be a positive number of hours")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.admin_token = load_admin_token()
    app.state.stale_after = snapshot_stale_after()
    engine = registry_engine()
    app.state.engine = engine
    try:
        yield
    finally:
        engine.dispose()


app = FastAPI(title="LZA Registry", lifespan=lifespan)
app.include_router(router)


@app.exception_handler(RequestValidationError)
async def handle_request_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
    if getattr(request.scope.get("route"), "operation_id", None) != "publishSnapshot":
        return await request_validation_exception_handler(request, exc)

    errors = []
    for error in exc.errors():
        if error["type"] == "extra_forbidden":
            errors.append("Unknown field in snapshot")
            continue
        field = ".".join(str(part) for part in error["loc"])
        errors.append(f"{field}: {error['msg']}")
    return JSONResponse(status_code=422, content={"detail": "; ".join(errors)})


@app.get("/", include_in_schema=False)
def registry_home() -> RedirectResponse:
    return RedirectResponse("docs")


@app.get("/healthz", operation_id="getHealth")
def health() -> HealthResponse:
    return HealthResponse()
