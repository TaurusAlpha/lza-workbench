"""Read-time installation views built from the latest publication and observed values."""

from datetime import UTC, datetime, timedelta

from pydantic import AwareDatetime, BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.sql import SQLColumnExpression
from sqlalchemy.sql.selectable import ScalarSelect

from lza_registry.models import Customer, Installation, InstallationStatus, Snapshot
from lza_registry.schemas import InstallationResponse, ManagementAccountId, RegistryId, RequiredText
from lza_registry.snapshot_schema import (
    ObservationOutcome,
    PublishedConfigurationRepository,
    PublishedInstallerStack,
    PublishedPipeline,
    ResourceObservation,
)


class ObservedValue[T](BaseModel):
    value: T | None
    latest_outcome: ObservationOutcome | None
    observed_at: AwareDatetime | None
    age_seconds: float | None
    stale: bool


class SnapshotCurrentView(BaseModel):
    installer_stack: ObservedValue[PublishedInstallerStack]
    configuration_repository: ObservedValue[PublishedConfigurationRepository]
    installer_pipeline: ObservedValue[PublishedPipeline]
    configuration_pipeline: ObservedValue[PublishedPipeline]
    configured_lza_version: ObservedValue[str]
    deployed_lza_version: ObservedValue[str]


class InstallationFreshness(BaseModel):
    customer_name: str
    last_received_at: AwareDatetime | None
    seconds_since_last_snapshot: float | None
    stale: bool
    current_view: SnapshotCurrentView


class InstallationListItem(InstallationFreshness):
    id: RegistryId
    customer_id: RegistryId
    status: InstallationStatus
    expected_management_account_id: ManagementAccountId
    expected_home_region: RequiredText


class InstallationDetail(InstallationResponse, InstallationFreshness):
    pass


def _latest_snapshot_column[T](
    column: SQLColumnExpression[T], resource: str | None = None
) -> ScalarSelect[T]:
    query = select(column).where(Snapshot.installation_id == Installation.id)
    if resource is not None:
        outcome = Snapshot.payload[resource]["observation"]["outcome"].as_string()
        query = query.where(outcome == ObservationOutcome.OBSERVED.value)
    return query.order_by(Snapshot.id.desc()).limit(1).correlate(Installation).scalar_subquery()


def _observed_value[T](
    value: T | None,
    observation: ResourceObservation | None,
    latest: ResourceObservation | None,
    now: datetime,
) -> ObservedValue[T]:
    observed_at = observation.observed_at if observation else None
    if observed_at is not None:
        observed_at = (
            observed_at.replace(tzinfo=UTC)
            if observed_at.tzinfo is None
            else observed_at.astimezone(UTC)
        )
    return ObservedValue(
        value=value,
        latest_outcome=latest.outcome if latest else None,
        observed_at=observed_at,
        age_seconds=max(0.0, (now - observed_at).total_seconds()) if observed_at else None,
        stale=observation is not None
        and latest is not None
        and latest.outcome != ObservationOutcome.OBSERVED,
    )


def _resource_view[
    T: (PublishedInstallerStack, PublishedConfigurationRepository, PublishedPipeline)
](
    resource_type: type[T], previous: dict | None, latest: dict | None, now: datetime
) -> ObservedValue[T]:
    value = resource_type.model_validate(previous) if previous is not None else None
    latest_observation = (
        ResourceObservation.model_validate(latest["observation"]) if latest else None
    )
    return _observed_value(value, value.observation if value else None, latest_observation, now)


def _current_view(
    latest: dict | None,
    installer: dict | None,
    repository: dict | None,
    installer_pipeline: dict | None,
    configuration_pipeline: dict | None,
    now: datetime,
) -> SnapshotCurrentView:
    latest = latest or {}
    installer_view = _resource_view(
        PublishedInstallerStack,
        installer["installer_stack"] if installer else None,
        latest.get("installer_stack"),
        now,
    )
    version_observation = installer_view.value.observation if installer_view.value else None
    latest_stack = latest.get("installer_stack")
    latest_stack_observation = (
        ResourceObservation.model_validate(latest_stack["observation"]) if latest_stack else None
    )
    return SnapshotCurrentView(
        installer_stack=installer_view,
        configuration_repository=_resource_view(
            PublishedConfigurationRepository,
            repository,
            latest.get("configuration_repository"),
            now,
        ),
        installer_pipeline=_resource_view(
            PublishedPipeline, installer_pipeline, latest.get("installer_pipeline"), now
        ),
        configuration_pipeline=_resource_view(
            PublishedPipeline, configuration_pipeline, latest.get("configuration_pipeline"), now
        ),
        configured_lza_version=_observed_value(
            installer["configured_lza_version"] if installer else None,
            version_observation,
            latest_stack_observation,
            now,
        ),
        deployed_lza_version=_observed_value(
            installer["deployed_lza_version"] if installer else None,
            version_observation,
            latest_stack_observation,
            now,
        ),
    )


def installation_views(
    session: Session,
    stale_after: timedelta,
    *,
    installation_id: str | None = None,
    customer_id: str | None = None,
    status: InstallationStatus | None = None,
) -> list[tuple[Installation, InstallationFreshness]]:
    query = (
        select(
            Installation,
            Customer.display_name.label("customer_name"),
            _latest_snapshot_column(Snapshot.received_at).label("received_at"),
            _latest_snapshot_column(Snapshot.payload).label("latest"),
            _latest_snapshot_column(Snapshot.payload, "installer_stack").label("installer"),
            _latest_snapshot_column(
                Snapshot.payload["configuration_repository"], "configuration_repository"
            ).label("repository"),
            _latest_snapshot_column(
                Snapshot.payload["installer_pipeline"], "installer_pipeline"
            ).label("installer_pipeline"),
            _latest_snapshot_column(
                Snapshot.payload["configuration_pipeline"], "configuration_pipeline"
            ).label("configuration_pipeline"),
        )
        .join(Customer, Customer.id == Installation.customer_id)
        .order_by(Installation.id)
    )
    if installation_id is not None:
        query = query.where(Installation.id == installation_id)
    if customer_id is not None:
        query = query.where(Installation.customer_id == customer_id)
    if status is not None:
        query = query.where(Installation.status == status)

    now = datetime.now(UTC)
    views = []
    for row in session.execute(query):
        elapsed = now - row.received_at if row.received_at is not None else None
        freshness = InstallationFreshness(
            customer_name=row.customer_name,
            last_received_at=row.received_at,
            seconds_since_last_snapshot=max(0.0, elapsed.total_seconds())
            if elapsed is not None
            else None,
            stale=elapsed is None or elapsed >= stale_after,
            current_view=_current_view(
                row.latest,
                row.installer,
                row.repository,
                row.installer_pipeline,
                row.configuration_pipeline,
                now,
            ),
        )
        views.append((row.Installation, freshness))
    return views
