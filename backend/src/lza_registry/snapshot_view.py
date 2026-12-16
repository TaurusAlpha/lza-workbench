"""Project generation status from timestamp-ordered v2 snapshot history."""

from datetime import UTC, datetime, timedelta

from pydantic import AwareDatetime, BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from lza_registry.models import Generation, Snapshot
from lza_registry.snapshot_schema import (
    ObservationOutcome,
    PublishedConfigurationRepository,
    PublishedInstallerStack,
    PublishedPipeline,
    ResourceObservation,
    SnapshotIntake,
)

type ResourceValue = PublishedInstallerStack | PublishedConfigurationRepository | PublishedPipeline


class ObservedValue[T](BaseModel):
    value: T | None
    last_observed_value: T | None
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


class GenerationDetail(BaseModel):
    id: str
    customer_id: str
    status: str
    installer_stack_id: str | None
    opened_by_collection_started_at: AwareDatetime | None
    closed_at: AwareDatetime | None
    last_received_at: AwareDatetime | None
    stale: bool
    current_view: SnapshotCurrentView


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _decode(snapshots: list[Snapshot]) -> list[tuple[Snapshot, SnapshotIntake]]:
    return [(snapshot, SnapshotIntake.model_validate(snapshot.payload)) for snapshot in snapshots]


def _resource_value[
    T: (PublishedInstallerStack, PublishedConfigurationRepository, PublishedPipeline)
](
    history: list[tuple[Snapshot, SnapshotIntake]],
    resource_name: str,
    model: type[T],
    now: datetime,
) -> ObservedValue[T]:
    latest_attempt: tuple[datetime, int, ResourceValue, ResourceObservation] | None = None
    comparable: tuple[datetime, int, ResourceValue, ResourceObservation] | None = None
    last_observed: tuple[datetime, int, ResourceValue, ResourceObservation] | None = None

    for snapshot, payload in history:
        resource: ResourceValue = getattr(payload, resource_name)
        observation = resource.observation
        outcome = observation.outcome
        attempt_at = _utc(observation.last_attempt_at)
        if attempt_at is None and outcome in (
            ObservationOutcome.OBSERVED,
            ObservationOutcome.ABSENT,
        ):
            attempt_at = _utc(observation.observed_at)
        if attempt_at is not None and (latest_attempt is None or attempt_at > latest_attempt[0]):
            latest_attempt = (attempt_at, snapshot.id, resource, observation)

        observed_at = _utc(observation.observed_at)
        if observed_at is None:
            continue
        candidate = (observed_at, snapshot.id, resource, observation)
        if outcome in (ObservationOutcome.OBSERVED, ObservationOutcome.ABSENT) and (
            comparable is None or observed_at > comparable[0]
        ):
            comparable = candidate
        if outcome == ObservationOutcome.OBSERVED and (
            last_observed is None or observed_at > last_observed[0]
        ):
            last_observed = candidate

    latest_outcome = latest_attempt[3].outcome if latest_attempt else None
    comparable_value = comparable[2] if comparable else None
    if comparable is not None and comparable[3].outcome == ObservationOutcome.ABSENT:
        comparable_value = None
    value = (
        model.model_validate(comparable_value.model_dump(mode="json")) if comparable_value else None
    )
    historical = (
        model.model_validate(last_observed[2].model_dump(mode="json"))
        if last_observed is not None
        else None
    )
    observed_at = comparable[0] if comparable is not None else None
    stale = historical is not None and latest_outcome != ObservationOutcome.OBSERVED
    return ObservedValue(
        value=value,
        last_observed_value=historical,
        latest_outcome=latest_outcome,
        observed_at=observed_at,
        age_seconds=max(0.0, (now - observed_at).total_seconds()) if observed_at else None,
        stale=stale,
    )


def _version_value(
    history: list[tuple[Snapshot, SnapshotIntake]],
    field_name: str,
    latest_outcome: ObservationOutcome | None,
    now: datetime,
) -> ObservedValue[str]:
    baseline: tuple[datetime, str] | None = None
    for _, payload in history:
        observation = payload.installer_stack.observation
        evidence_at = _utc(observation.observed_at)
        value = getattr(payload, field_name)
        if (
            evidence_at is not None
            and observation.outcome == ObservationOutcome.OBSERVED
            and value is not None
            and (baseline is None or evidence_at > baseline[0])
        ):
            baseline = evidence_at, value
    observed_at = baseline[0] if baseline is not None else None
    value = baseline[1] if baseline is not None else None
    return ObservedValue(
        value=value,
        last_observed_value=value,
        latest_outcome=latest_outcome,
        observed_at=observed_at,
        age_seconds=max(0.0, (now - observed_at).total_seconds()) if observed_at else None,
        stale=value is not None and latest_outcome != ObservationOutcome.OBSERVED,
    )


def generation_view(
    session: Session, generation_id: str, stale_after: timedelta
) -> GenerationDetail | None:
    generation = session.get(Generation, generation_id)
    if generation is None:
        return None
    snapshots = list(
        session.scalars(
            select(Snapshot).where(Snapshot.generation_id == generation_id).order_by(Snapshot.id)
        )
    )
    history = _decode(snapshots)
    now = datetime.now(UTC)
    last_received = max((snapshot.received_at for snapshot in snapshots), default=None)
    elapsed = now - last_received if last_received is not None else None
    stack = _resource_value(history, "installer_stack", PublishedInstallerStack, now)
    current = SnapshotCurrentView(
        installer_stack=stack,
        configuration_repository=_resource_value(
            history, "configuration_repository", PublishedConfigurationRepository, now
        ),
        installer_pipeline=_resource_value(history, "installer_pipeline", PublishedPipeline, now),
        configuration_pipeline=_resource_value(
            history, "configuration_pipeline", PublishedPipeline, now
        ),
        configured_lza_version=_version_value(
            history, "configured_lza_version", stack.latest_outcome, now
        ),
        deployed_lza_version=_version_value(
            history, "deployed_lza_version", stack.latest_outcome, now
        ),
    )
    return GenerationDetail(
        id=generation.id,
        customer_id=generation.customer_id,
        status=generation.status.value,
        installer_stack_id=generation.installer_stack_id,
        opened_by_collection_started_at=generation.opened_by_collection_started_at,
        closed_at=generation.closed_at,
        last_received_at=last_received,
        stale=elapsed is None or elapsed >= stale_after,
        current_view=current,
    )
