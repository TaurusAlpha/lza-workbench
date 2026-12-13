"""Administrator bearer-token configuration and authentication."""

import os
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer_scheme = HTTPBearer(auto_error=False, scheme_name="RegistryAdmin")


def load_admin_token() -> bytes:
    token = os.environ.get("REGISTRY_ADMIN_TOKEN", "")
    if len(token) < 24:
        raise RuntimeError("REGISTRY_ADMIN_TOKEN must be at least 24 characters")
    return token.encode("utf-8")


def require_admin(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> None:
    if credentials is None or not compare_digest(
        credentials.credentials.encode("utf-8"), request.app.state.admin_token
    ):
        raise HTTPException(
            status_code=401,
            detail="Administrator authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
