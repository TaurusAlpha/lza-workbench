"""Versioned wire contract for snapshots published to the registry."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from lza_registry.schemas import ManagementAccountId

type Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]
type PublicationId = Annotated[
    str, Field(pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9_.-]*|-[a-z0-9-]{0,62})$")
]
type LzaVersion = Annotated[str, Field(pattern=r"^(?:release/)?[A-Za-z0-9][A-Za-z0-9_.+-]*$")]
type StackId = Annotated[
    str,
    Field(
        pattern=r"^arn:[a-z0-9-]+:cloudformation:[a-z0-9-]+:[0-9]{12}:stack/[A-Za-z0-9-]+/[A-Za-z0-9-]+$"
    ),
]


class ObservationOutcome(StrEnum):
    OBSERVED = "OBSERVED"
    ABSENT = "ABSENT"
    ACCESS_DENIED = "ACCESS_DENIED"
    AUTH_UNAVAILABLE = "AUTH_UNAVAILABLE"
    COLLECTION_FAILED = "COLLECTION_FAILED"
    NOT_COLLECTED = "NOT_COLLECTED"


class _SnapshotModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class ResourceObservation(_SnapshotModel):
    outcome: ObservationOutcome
    observed_at: AwareDatetime | None
    last_attempt_at: AwareDatetime | None

    @model_validator(mode="after")
    def require_outcome_timestamp(self) -> "ResourceObservation":
        if self.outcome in (ObservationOutcome.OBSERVED, ObservationOutcome.ABSENT):
            if self.observed_at is None:
                raise ValueError(f"{self.outcome.value} observations require observed_at")
        elif self.outcome != ObservationOutcome.NOT_COLLECTED and self.last_attempt_at is None:
            raise ValueError(f"{self.outcome.value} observations require last_attempt_at")
        return self


class PublishedInstallerStack(_SnapshotModel):
    name: Identifier
    stack_id: StackId | None
    status: Annotated[str, Field(pattern=r"^[A-Z][A-Z_]*$")] | None
    observation: ResourceObservation


class PublishedPipeline(_SnapshotModel):
    name: Identifier
    execution_id: Identifier | None
    status: Annotated[str, Field(pattern=r"^(?:[A-Za-z_]+|Not Started|Not Deployed)$")] | None
    observation: ResourceObservation


class PublishedConfigurationRepository(_SnapshotModel):
    type: Literal["s3", "codecommit", "codeconnection", "git"]
    location: Annotated[str, Field(pattern=r"^[^\x00]+$")] | None
    observation: ResourceObservation


class SnapshotIntake(_SnapshotModel):
    schema_version: Literal[2]
    customer_id: PublicationId
    collection_started_at: AwareDatetime
    management_account_id: ManagementAccountId
    home_region: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)+$")]
    configured_lza_version: LzaVersion
    deployed_lza_version: LzaVersion | None
    installer_stack: PublishedInstallerStack
    configuration_repository: PublishedConfigurationRepository
    installer_pipeline: PublishedPipeline
    configuration_pipeline: PublishedPipeline

    @field_validator("schema_version", mode="before")
    @classmethod
    def require_v2(cls, value: object) -> int:
        if type(value) is not int or value != 2:
            raise ValueError("Unsupported schema_version. Supported version: 2")
        return value


class SnapshotAccepted(BaseModel):
    received_at: AwareDatetime
