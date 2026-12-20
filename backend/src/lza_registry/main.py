"""FastAPI startup, validation errors, liveness, and web serving for the registry."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from lza_registry import jobs, onboarding, workers
from lza_registry.api import router
from lza_registry.auth import require_web_auth_schema
from lza_registry.auth import router as auth_router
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
    app.state.stale_after = snapshot_stale_after()
    engine = registry_engine()
    app.state.engine = engine
    try:
        require_web_auth_schema(engine)
        yield
    finally:
        engine.dispose()


app = FastAPI(title="LZA Registry", lifespan=lifespan)
app.include_router(router)
app.include_router(auth_router)
app.include_router(workers.router)
app.include_router(onboarding.router)
app.include_router(jobs.worker_router)
registry_root = Path(os.environ.get("REGISTRY_WEB_ROOT", Path(__file__).resolve().parents[2]))
web_dist = registry_root.parent / "frontend" / "dist"
if (web_dist / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=web_dist / "assets"), name="web-assets")


@app.exception_handler(RequestValidationError)
async def handle_request_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
    operation_id = getattr(request.scope.get("route"), "operation_id", None)
    if operation_id == "login":
        return JSONResponse(status_code=422, content={"detail": "Sign-in failed"})
    if operation_id in {
        "enqueueJob",
        "claimJob",
        "heartbeatJob",
        "completeJob",
    }:
        return JSONResponse(status_code=422, content={"detail": "Invalid job request"})
    if operation_id in {"enrollWorker", "createWorker", "onboardCustomer"}:
        return JSONResponse(status_code=422, content={"detail": "Invalid worker request"})
    if operation_id not in {"publishCustomerSnapshot", "publishWorkerSnapshot"}:
        return await request_validation_exception_handler(request, exc)

    errors = []
    for error in exc.errors():
        if error["type"] == "extra_forbidden":
            errors.append("Unknown field in snapshot")
            continue
        field = ".".join(str(part) for part in error["loc"])
        errors.append(f"{field}: {error['msg']}")
    return JSONResponse(status_code=422, content={"detail": "; ".join(errors)})


@app.get("/", include_in_schema=False, response_model=None)
def registry_home() -> FileResponse | RedirectResponse:
    index = web_dist / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return RedirectResponse("docs")


@app.get("/registry/README.md", include_in_schema=False)
def registry_readme() -> FileResponse:
    return FileResponse(registry_root / "README.md", media_type="text/plain")


@app.get("/healthz", operation_id="getHealth")
def health() -> HealthResponse:
    return HealthResponse()
