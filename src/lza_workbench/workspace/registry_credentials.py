"""Load the local registry administrator credential outside workspace storage."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from pydantic import SecretStr

from lza_workbench.errors import LzaError

_TOKEN_ENV = "LZA_REGISTRY_TOKEN"
_TOKEN_FILE = Path(".config/lza-workbench/registry-token")


def load_registry_token(workspace_dir: Path) -> SecretStr:
    token = os.environ.get(_TOKEN_ENV, "").strip()
    if token:
        return SecretStr(token)

    try:
        path = Path.home() / _TOKEN_FILE
        directory = path.parent.resolve()
        if directory.is_relative_to(workspace_dir.resolve()) or any(
            (parent / ".git").exists() for parent in (directory, *directory.parents)
        ):
            raise LzaError("Keep the registry credential file outside the workspace and Git repositories.")

        # Check the descriptor we read and refuse symlinks and special files.
        fd = os.open(directory / path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8") as handle:
            mode = os.fstat(handle.fileno()).st_mode
            if not stat.S_ISREG(mode) or mode & (stat.S_IRWXG | stat.S_IRWXO):
                raise LzaError(f"Use a regular registry credential file with mode 0600 at ~/{_TOKEN_FILE}.")
            token = handle.read().strip()
    except FileNotFoundError:
        token = ""
    except (OSError, UnicodeError, RuntimeError):
        raise LzaError(
            f"Cannot read the registry credential. Set {_TOKEN_ENV} or use a readable UTF-8 "
            f"credential file with mode 0600 at ~/{_TOKEN_FILE}."
        ) from None

    if not token:
        raise LzaError(f"Registry token is missing. Set {_TOKEN_ENV} or save the token in ~/{_TOKEN_FILE} with mode 0600.")
    return SecretStr(token)
