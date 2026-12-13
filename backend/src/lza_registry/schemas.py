"""Typed API contracts for registry registration, lookup, and health."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from lza_registry.models import InstallationStatus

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


class InstallationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: RegistryId
    expected_management_account_id: ManagementAccountId
    expected_home_region: RequiredText
    expected_installer_stack_name: RequiredText


class CustomerResponse(CustomerCreate):
    model_config = ConfigDict(from_attributes=True)

    created_at: AwareDatetime


class InstallationResponse(InstallationCreate):
    model_config = ConfigDict(from_attributes=True)

    customer_id: RegistryId
    installer_stack_id: str | None
    status: InstallationStatus
    closed_at: AwareDatetime | None
    created_at: AwareDatetime


class RegistryError(BaseModel):
    detail: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
