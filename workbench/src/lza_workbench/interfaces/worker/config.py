"""Restricted local customer bindings for one HTTPS registry."""

import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

import httpx2
from pydantic import BaseModel, Field, HttpUrl, SecretStr, ValidationError, field_validator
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
    worker_id: str | None = None
    credential: SecretStr | None = None
    registry_url: HttpUrl
    default_allowed_job_types: list[JobType] = ["status.publish"]
    workspace_root: Path | None = None
    customers: dict[CustomerId, Binding] = Field(default_factory=dict)

    @field_validator("registry_url")
    @classmethod
    def https_only(cls, url: HttpUrl) -> HttpUrl:
        if (
            url.scheme != "https"
            or url.username
            or url.password
            or url.query is not None
            or url.fragment is not None
        ):
            raise ValueError("Expected a registry HTTPS URL")
        return url

    @field_validator("workspace_root")
    @classmethod
    def absolute_workspace_root(cls, root: Path | None) -> Path | None:
        if root is not None and not root.expanduser().is_absolute():
            raise ValueError("workspace_root must be an absolute path")
        return root

    def enabled(self, customer_id: str) -> bool:
        binding = self.customers.get(customer_id)
        if binding is None:
            return False
        allowed = binding.allowed_job_types
        return "status.publish" in (self.default_allowed_job_types if allowed is None else allowed)


def config_path() -> Path:
    return Path.home() / ".config/lza-workbench/worker.yaml"


def private_config_path() -> Path:
    path = config_path()
    folder = path.parent.resolve()
    if any((parent / ".git").exists() for parent in (folder, *folder.parents)):
        raise LzaError("Keep worker.yaml outside Git repositories.")
    return path


def load_config() -> WorkerConfig:
    path = private_config_path()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8") as handle:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid()
            ):
                raise LzaError("Use a regular worker.yaml owned by you with mode 0600.")
            config = WorkerConfig.model_validate(YAML(typ="safe").load(handle))
            directory = path.parent.resolve()
            if any(
                directory.is_relative_to(b.workspace_dir.resolve())
                for b in config.customers.values()
            ):
                raise LzaError("Keep worker.yaml outside all bound workspaces.")
            return config
    except (OSError, ValueError, YAMLError):
        raise LzaError(
            "Cannot load worker.yaml. Check the configuration or run lza worker bind."
        ) from None


def bind(workspace_dir: Path) -> str:
    workspace = load_workspace_context(workspace_dir, include_state=False)
    link = workspace.config.registry
    if link is None or link.url.scheme != "https" or not workspace.config.aws.account_id:
        raise LzaError("Configure an HTTPS registry link and aws.account_id in lza-workspace.yaml.")
    path = private_config_path()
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
    config = existing or WorkerConfig(registry_url=str(link.url))
    config.customers = customers
    save_config(config)
    return link.customer_id


def save_config(config: WorkerConfig) -> None:
    path = private_config_path()
    temp = None
    try:
        data = config.model_dump(mode="json", exclude_none=True)
        if config.credential:
            data["credential"] = config.credential.get_secret_value()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            YAML(typ="safe").dump(data, handle)
        os.replace(temp, path)
    except (OSError, YAMLError):
        raise LzaError("Cannot save worker.yaml. Check directory permissions.") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


class EnrollmentResult(BaseModel, extra="forbid"):
    worker_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    credential: str = Field(pattern=r"^lzw_[A-Za-z0-9_-]{43}$", repr=False)


def register(registry_url: str, enrollment_token: str) -> str:
    path = private_config_path()
    existing = load_config() if path.exists() or path.is_symlink() else None
    try:
        config = WorkerConfig(registry_url=registry_url)
    except ValidationError:
        raise LzaError("Enter a valid HTTPS registry URL.") from None
    if existing is not None:
        if existing.registry_url != config.registry_url:
            raise LzaError("Registry URL differs from worker.yaml.")
        config = existing
    try:
        with httpx2.Client(verify=True, follow_redirects=False, timeout=10) as client:
            response = client.post(
                f"{str(config.registry_url).rstrip('/')}/api/v1/worker/enroll",
                json={"enrollment_token": enrollment_token},
            )
            response.raise_for_status()
            result = EnrollmentResult.model_validate_json(response.content)
    except (httpx2.HTTPError, ValidationError):
        raise LzaError(
            "Enrollment failed. Check HTTPS connectivity and request a fresh token if needed."
        ) from None
    config.worker_id = result.worker_id
    config.credential = SecretStr(result.credential)
    save_config(config)
    return result.worker_id
