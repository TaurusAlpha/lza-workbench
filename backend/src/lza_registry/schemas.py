"""Typed API contracts for registry registration, lookup, and health."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from lza_registry.models import GenerationStatus

type RegistryId = Annotated[
    str, StringConstraints(min_length=1, max_length=63, pattern=r"^[a-z0-9-]+$")
]
type ManagementAccountId = Annotated[
    str, StringConstraints(min_length=12, max_length=12, pattern=r"^[0-9]{12}$")
]
type RequiredText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00]+$")
]


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: RegistryId
    display_name: RequiredText
    expected_management_account_id: ManagementAccountId
    expected_home_region: RequiredText
    expected_installer_stack_name: RequiredText


class CustomerResponse(CustomerCreate):
    model_config = ConfigDict(from_attributes=True)

    created_at: AwareDatetime


class GenerationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: RegistryId
    customer_id: RegistryId
    installer_stack_id: str | None
    status: GenerationStatus
    opened_by_collection_started_at: AwareDatetime | None
    closed_at: AwareDatetime | None
    closed_reason: str | None
    created_at: AwareDatetime


class RegistryError(BaseModel):
    detail: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class SnapshotHistoryResponse(BaseModel):
    id: int
    received_at: AwareDatetime
    payload: dict[str, object]


class GenerationClose(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: RequiredText
    confirmed_terminal_uninstall: bool = False
    installer_stack_id: str | None = None
