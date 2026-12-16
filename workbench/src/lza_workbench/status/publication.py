"""Project Workbench status into a versioned snapshot for registry publication."""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

if TYPE_CHECKING:
    from lza_workbench.status.summary import (
        ConfigurationRepoSummary,
        InstallerStackSummary,
        PipelineSummary,
        RootStatusResult,
    )
    from lza_workbench.workspace.schema import CustomerEnvironmentTarget


RepositoryType = Literal["s3", "codecommit", "codeconnection", "git"]

_Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]
_CustomerId = Annotated[str, Field(min_length=1, max_length=63, pattern=r"^[a-z0-9-]+$")]
_Version = Annotated[str, Field(pattern=r"^(?:release/)?[A-Za-z0-9][A-Za-z0-9_.+-]*$")]
_AccountId = Annotated[str, Field(pattern=r"^[0-9]{12}$")]
_StackId = Annotated[
    str,
    Field(pattern=r"^arn:[a-z0-9-]+:cloudformation:[a-z0-9-]+:[0-9]{12}:stack/[A-Za-z0-9-]+/[A-Za-z0-9-]+$"),
]
_StackStatus = Annotated[str, Field(pattern=r"^[A-Z][A-Z_]*$")]
_PipelineStatus = Annotated[str, Field(pattern=r"^(?:[A-Za-z_]+|Not Started|Not Deployed)$")]

_REPOSITORY_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_S3_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_GIT_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?")
_LOOPBACK_HOST = re.compile(r"(?:.+\.)?localhost|127(?:\.[0-9]+){3}")
_GIT_PATH = re.compile(r"/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*")
_GIT_SCP_REMOTE = re.compile(
    r"(?:(?P<user>[A-Za-z0-9_.-]+)@)?(?P<host>[A-Za-z0-9.-]{2,}):(?P<path>[^?#]+)"
)


def _normalize_git_location(value: str) -> str | None:
    if "://" not in value:
        remote = _GIT_SCP_REMOTE.fullmatch(value)
        if remote is None or (remote["user"] is None and "." not in remote["host"]):
            return None
        value = f"ssh://{remote['host']}/{remote['path'].lstrip('/')}"

    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None

    if parts.scheme not in {"http", "https", "ssh", "git"} or not host:
        return None
    path = parts.path.rstrip("/")
    if not _GIT_HOST.fullmatch(host) or _LOOPBACK_HOST.fullmatch(host):
        return None
    if not _GIT_PATH.fullmatch(path):
        return None
    if {".", ".."}.intersection(path.split("/")):
        return None

    authority = f"{host}:{port}" if port is not None else host
    return urlunsplit((parts.scheme, authority, path, "", ""))


def normalize_repository_location(repository_type: RepositoryType, value: str | None) -> str | None:
    """Keep only the remote repository identity from a configured locator."""
    if value is None:
        return None
    value = value.strip()
    if not value or "\\" in value or any(char.isspace() or not char.isprintable() for char in value):
        return None

    match repository_type:
        case "git":
            return _normalize_git_location(value)
        case "s3":
            bucket = value
            if value.startswith("s3://"):
                try:
                    parts = urlsplit(value)
                    if parts.port is not None:
                        return None
                    bucket = parts.hostname or ""
                except ValueError:
                    return None
            return f"s3://{bucket}" if _S3_BUCKET.fullmatch(bucket) else None
        case "codecommit":
            return value if _REPOSITORY_NAME.fullmatch(value) else None
        case "codeconnection":
            parts = value.split("/")
            return value if len(parts) == 2 and all(_REPOSITORY_NAME.fullmatch(part) for part in parts) else None


class PublicationOutcome(StrEnum):
    OBSERVED = "OBSERVED"
    ABSENT = "ABSENT"
    ACCESS_DENIED = "ACCESS_DENIED"
    AUTH_UNAVAILABLE = "AUTH_UNAVAILABLE"
    COLLECTION_FAILED = "COLLECTION_FAILED"
    NOT_COLLECTED = "NOT_COLLECTED"


class _PublicationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class ResourceObservation(_PublicationModel):
    outcome: PublicationOutcome
    observed_at: AwareDatetime | None
    last_attempt_at: AwareDatetime | None

    @model_validator(mode="after")
    def require_outcome_timestamp(self) -> ResourceObservation:
        if self.outcome in (PublicationOutcome.OBSERVED, PublicationOutcome.ABSENT):
            if self.observed_at is None:
                raise ValueError(f"{self.outcome.value} observations require observed_at")
        elif self.outcome != PublicationOutcome.NOT_COLLECTED and self.last_attempt_at is None:
            raise ValueError(f"{self.outcome.value} observations require last_attempt_at")
        return self


class PublishedInstallerStack(_PublicationModel):
    name: _Identifier
    stack_id: _StackId | None
    status: _StackStatus | None
    observation: ResourceObservation


class PublishedPipeline(_PublicationModel):
    name: _Identifier
    execution_id: _Identifier | None
    status: _PipelineStatus | None
    observation: ResourceObservation


class PublishedConfigurationRepository(_PublicationModel):
    type: RepositoryType
    location: str | None
    observation: ResourceObservation

    @field_validator("location")
    @classmethod
    def _normalize_location(cls, value: str | None, info: ValidationInfo) -> str | None:
        repository_type = info.data.get("type")
        return normalize_repository_location(repository_type, value) if repository_type else None


class PublicationSnapshot(_PublicationModel):
    schema_version: Literal[2]
    customer_id: _CustomerId
    collection_started_at: AwareDatetime
    management_account_id: _AccountId
    home_region: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)+$")]
    configured_lza_version: _Version
    deployed_lza_version: _Version | None
    installer_stack: PublishedInstallerStack
    configuration_repository: PublishedConfigurationRepository
    installer_pipeline: PublishedPipeline
    configuration_pipeline: PublishedPipeline

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_integer_version(cls, value: object) -> int:
        if type(value) is not int or value != 2:
            raise ValueError("Unsupported schema_version. Supported version: 2")
        return value


def _project_observation(
    summary: InstallerStackSummary | ConfigurationRepoSummary | PipelineSummary,
) -> ResourceObservation:
    return ResourceObservation(
        outcome=PublicationOutcome(summary.outcome.value),
        observed_at=summary.observed_at,
        last_attempt_at=summary.last_attempt_at,
    )


def _project_pipeline(summary: PipelineSummary) -> PublishedPipeline:
    return PublishedPipeline(
        name=summary.name,
        execution_id=summary.execution_id,
        status=summary.status,
        observation=_project_observation(summary),
    )


def _project_repository(
    target: CustomerEnvironmentTarget,
    summary: ConfigurationRepoSummary,
) -> PublishedConfigurationRepository:
    repository = target.configuration_repository
    match repository.type:
        case "s3":
            location = repository.bucket
            if location is None and target.account_id is not None and summary.repository_type == "s3":
                location = summary.target
        case "codecommit":
            location = repository.repository_name
        case "codeconnection":
            location = (
                f"{repository.owner}/{repository.repository_name}"
                if repository.owner and repository.repository_name
                else None
            )
        case "git":
            location = repository.repository or repository.repository_name

    return PublishedConfigurationRepository(
        type=repository.type,
        location=location,
        observation=_project_observation(summary),
    )


def project_publication_snapshot(
    *,
    customer_id: str,
    collection_started_at: datetime,
    target: CustomerEnvironmentTarget,
    status: RootStatusResult,
) -> PublicationSnapshot:
    return PublicationSnapshot(
        schema_version=2,
        customer_id=customer_id,
        collection_started_at=collection_started_at,
        management_account_id=target.account_id,
        home_region=target.region,
        configured_lza_version=target.lza.version,
        deployed_lza_version=status.installer.deployed_version,
        installer_stack=PublishedInstallerStack(
            name=status.installer.name,
            stack_id=status.installer.stack_id,
            status=status.installer.status,
            observation=_project_observation(status.installer),
        ),
        configuration_repository=_project_repository(target, status.configuration_repo),
        installer_pipeline=_project_pipeline(status.installer_pipeline),
        configuration_pipeline=_project_pipeline(status.configuration_pipeline),
    )
