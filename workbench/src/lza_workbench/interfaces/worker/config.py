"""Restricted local customer bindings for one HTTPS registry."""

import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, HttpUrl, ValidationError, field_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from lza_workbench.errors import LzaError
from lza_workbench.workspace.context import load_workspace_context

type JobType = Literal["status.publish"]
type CustomerId = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,63}$")]


class Binding(BaseModel, extra="forbid"):
    workspace_dir: Path
    aws_profile: str | None = None
    role_arn: str | None = None
    allowed_job_types: list[JobType] | None = None

    @field_validator("workspace_dir")
    @classmethod
    def absolute_path(cls, path: Path) -> Path:
        if not path.is_absolute():
            raise ValueError("Expected an absolute workspace directory")
        return path


class WorkerConfig(BaseModel, extra="forbid"):
    worker_id: str = Field(pattern=r"^[a-zA-Z0-9._:-]{1,128}$")
    worker_label: str = Field(pattern=r"^[a-zA-Z0-9 ._-]{1,80}$")
    registry_url: HttpUrl
    default_allowed_job_types: list[JobType] = ["status.publish"]
    customers: dict[CustomerId, Binding] = Field(min_length=1)

    @field_validator("registry_url")
    @classmethod
    def https_only(cls, url: HttpUrl) -> HttpUrl:
        if (url.scheme != "https" or url.username or url.password
                or url.query is not None or url.fragment is not None):
            raise ValueError("Expected a registry HTTPS URL")
        return url

    def enabled(self, customer_id: str) -> bool:
        binding = self.customers.get(customer_id)
        if binding is None:
            return False
        allowed = binding.allowed_job_types
        return "status.publish" in (self.default_allowed_job_types if allowed is None else allowed)


def config_path() -> Path:
    return Path.home() / ".config/lza-workbench/worker.yaml"


def load_config() -> WorkerConfig:
    try:
        fd = os.open(config_path(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8") as handle:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_uid != os.getuid()):
                raise LzaError("Use a regular worker.yaml owned by you with mode 0600.")
            config = WorkerConfig.model_validate(YAML(typ="safe").load(handle))
            directory = config_path().parent.resolve()
            if any(directory.is_relative_to(b.workspace_dir.resolve()) for b in config.customers.values()):
                raise LzaError("Keep worker.yaml outside all bound workspaces.")
            return config
    except (OSError, ValueError, YAMLError):
        raise LzaError("Cannot load worker.yaml. Check the configuration or run lza worker bind.") from None


def bind(workspace_dir: Path, label: str | None = None) -> str:
    workspace = load_workspace_context(workspace_dir, include_state=False)
    link = workspace.config.registry
    if link is None or link.url.scheme != "https" or not workspace.config.aws.account_id:
        raise LzaError("Configure an HTTPS registry link and aws.account_id in lza-workspace.yaml.")
    path = config_path()
    if path.parent.resolve().is_relative_to(workspace.workspace_dir):
        raise LzaError("Keep worker.yaml outside the workspace.")
    existing = load_config() if path.exists() or path.is_symlink() else None
    if existing and str(existing.registry_url) != str(link.url):
        raise LzaError("Workspace registry URL differs from worker.yaml.")
    customers = existing.customers.copy() if existing else {}
    previous = customers.get(link.customer_id)
    if previous and previous.workspace_dir != workspace.workspace_dir:
        raise LzaError("Customer already bound elsewhere. Review the binding in worker.yaml.")
    customers[link.customer_id] = previous or Binding(workspace_dir=workspace.workspace_dir)
    try:
        config = WorkerConfig(
            worker_id=existing.worker_id if existing else uuid4().hex,
            worker_label=label or (existing.worker_label if existing else "Local worker"),
            registry_url=str(link.url),
            default_allowed_job_types=existing.default_allowed_job_types if existing else ["status.publish"],
            customers=customers,
        )
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
            YAML(typ="safe").dump(config.model_dump(mode="json", exclude_none=True), handle)
        os.replace(handle.name, path)
    except (OSError, ValidationError, YAMLError):
        raise LzaError("Cannot save worker.yaml. Check the worker label and directory permissions.") from None
    return link.customer_id
