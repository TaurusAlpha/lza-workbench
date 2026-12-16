"""Derive and page generation-scoped observed changes from snapshot history."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import groupby
from typing import TYPE_CHECKING, Literal

from pydantic import AwareDatetime, BaseModel

from lza_registry.snapshot_schema import (
    ObservationOutcome,
    PublishedConfigurationRepository,
    PublishedPipeline,
    ResourceObservation,
    SnapshotIntake,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

ResourceField = Literal[
    "installer_stack", "configuration_repository", "installer_pipeline", "configuration_pipeline"
]
type PipelineField = Literal["installer_pipeline", "configuration_pipeline"]
type ChangeField = Literal[
    ResourceField,
    "configured_lza_version",
    "deployed_lza_version",
    "installer_stack.status",
    "installer_pipeline.name",
    "installer_pipeline.status",
    "configuration_pipeline.name",
    "configuration_pipeline.status",
]
type ChangeCategory = Literal[
    "version_change",
    "stack_status_change",
    "resource_absent",
    "resource_reappeared",
    "repository_change",
    "pipeline_identity_change",
    "pipeline_result_change",
]
type ChangeSeverity = Literal["INFO", "WARNING"]


class ChangeContext(BaseModel):
    previous_execution_id: str | None = None
    current_execution_id: str | None = None
    previous_repository_type_snapshot_id: int | None = None
    previous_repository_location_snapshot_id: int | None = None


class ObservedChange(BaseModel):
    generation_id: str
    customer_id: str
    field: ChangeField
    category: ChangeCategory
    severity: ChangeSeverity
    previous_value: str
    current_value: str
    context: ChangeContext | None = None
    previous_snapshot_id: int
    current_snapshot_id: int
    observed_at: AwareDatetime | None
    received_at: AwareDatetime
    actor: Literal["unknown"] = "unknown"


class ChangesPage(BaseModel):
    items: list[ObservedChange]
    total: int


@dataclass(frozen=True)
class AcceptedSnapshot:
    snapshot_id: int
    received_at: datetime
    payload: SnapshotIntake
    generation_id: str


@dataclass(frozen=True)
class _Value:
    value: str
    snapshot_id: int
    execution_id: str | None = None
    evidence_at: datetime | None = None


@dataclass
class _ResourceBaseline:
    presence: _Value | None = None
    evidence_at: datetime | None = None
    values: dict[str, _Value] = field(default_factory=dict)

    def compare(self, field_name: str, current: _Value | None) -> _Value | None:
        if current is None:
            return None
        previous = self.values.get(field_name)
        if (
            previous is not None
            and current.evidence_at is not None
            and previous.evidence_at is not None
            and current.evidence_at <= previous.evidence_at
        ):
            return None
        self.values[field_name] = current
        if previous is not None and previous.value != current.value:
            return previous
        return None


@dataclass(frozen=True)
class _ResourceSnapshot:
    snapshot: AcceptedSnapshot
    observation: ResourceObservation

    def value(self, value: str, execution_id: str | None = None) -> _Value:
        evidence = self.observation.observed_at or self.observation.last_attempt_at
        if evidence is not None:
            evidence = (
                evidence.replace(tzinfo=UTC)
                if evidence.tzinfo is None
                else evidence.astimezone(UTC)
            )
        return _Value(value, self.snapshot.snapshot_id, execution_id, evidence)

    def change(
        self,
        field_name: ChangeField,
        category: ChangeCategory,
        severity: ChangeSeverity,
        previous: _Value,
        current: _Value,
        context: ChangeContext | None = None,
    ) -> ObservedChange:
        observed_at = self.observation.observed_at
        if observed_at is not None:
            # Match the current view's UTC interpretation of older, naive observations.
            observed_at = (
                observed_at.replace(tzinfo=UTC)
                if observed_at.tzinfo is None
                else observed_at.astimezone(UTC)
            )
        return ObservedChange(
            generation_id=self.snapshot.generation_id,
            customer_id=self.snapshot.payload.customer_id,
            field=field_name,
            category=category,
            severity=severity,
            previous_value=previous.value,
            current_value=current.value,
            context=context,
            previous_snapshot_id=previous.snapshot_id,
            current_snapshot_id=current.snapshot_id,
            observed_at=observed_at,
            received_at=self.snapshot.received_at,
        )

    def advance_presence(
        self, resource: ResourceField, baseline: _ResourceBaseline, changes: list[ObservedChange]
    ) -> bool:
        outcome = self.observation.outcome
        if outcome not in (ObservationOutcome.OBSERVED, ObservationOutcome.ABSENT):
            return False

        current = self.value(outcome.value.lower())
        previous = baseline.presence
        if (
            baseline.evidence_at is not None
            and current.evidence_at is not None
            and current.evidence_at <= baseline.evidence_at
        ):
            return False
        baseline.evidence_at = current.evidence_at
        baseline.presence = current
        absent = outcome == ObservationOutcome.ABSENT
        if previous is not None and previous.value != current.value:
            changes.append(
                self.change(
                    resource,
                    "resource_absent" if absent else "resource_reappeared",
                    "WARNING" if absent else "INFO",
                    previous,
                    current,
                )
            )
            baseline.values.clear()
        return not absent


def _installer_changes(
    resource: _ResourceSnapshot, baseline: _ResourceBaseline, changes: list[ObservedChange]
) -> None:
    payload = resource.snapshot.payload
    for field_name, version in (
        ("configured_lza_version", payload.configured_lza_version),
        ("deployed_lza_version", payload.deployed_lza_version),
    ):
        if version is not None:
            current = resource.value(version.removeprefix("release/"))
            if previous := baseline.compare(field_name, current):
                changes.append(
                    resource.change(field_name, "version_change", "INFO", previous, current)
                )

    status = payload.installer_stack.status
    if status is not None and not status.endswith("_IN_PROGRESS"):
        current = resource.value(status)
        if previous := baseline.compare("status", current):
            severity = "WARNING" if "FAILED" in status or "ROLLBACK" in status else "INFO"
            changes.append(
                resource.change(
                    "installer_stack.status", "stack_status_change", severity, previous, current
                )
            )


def _repository_change(
    resource: _ResourceSnapshot,
    baseline: _ResourceBaseline,
    repository: PublishedConfigurationRepository,
) -> ObservedChange | None:
    current_type = resource.value(repository.type)
    current_location = (
        resource.value(repository.location) if repository.location is not None else None
    )
    old_type = baseline.compare("type", current_type)
    old_location = baseline.compare("location", current_location)
    if old_type is None and old_location is None:
        return None

    context = None
    if old_type is not None and old_location is not None and current_location is not None:
        previous = _Value(
            f"{old_type.value}: {old_location.value}",
            max(old_type.snapshot_id, old_location.snapshot_id),
        )
        current = resource.value(f"{current_type.value}: {current_location.value}")
        if old_type.snapshot_id != old_location.snapshot_id:
            context = ChangeContext(
                previous_repository_type_snapshot_id=old_type.snapshot_id,
                previous_repository_location_snapshot_id=old_location.snapshot_id,
            )
    elif old_type is not None:
        previous, current = old_type, current_type
    else:
        assert old_location is not None and current_location is not None
        previous, current = old_location, current_location
    return resource.change(
        "configuration_repository", "repository_change", "INFO", previous, current, context
    )


_PIPELINE_FIELDS: dict[PipelineField, tuple[ChangeField, ChangeField]] = {
    "installer_pipeline": ("installer_pipeline.name", "installer_pipeline.status"),
    "configuration_pipeline": ("configuration_pipeline.name", "configuration_pipeline.status"),
}


def _pipeline_changes(
    resource: _ResourceSnapshot,
    baseline: _ResourceBaseline,
    pipeline_field: PipelineField,
    pipeline: PublishedPipeline,
    changes: list[ObservedChange],
) -> None:
    name_field, status_field = _PIPELINE_FIELDS[pipeline_field]
    name = resource.value(pipeline.name)
    if previous := baseline.compare("name", name):
        changes.append(
            resource.change(name_field, "pipeline_identity_change", "INFO", previous, name)
        )
        baseline.values.pop("status", None)

    if pipeline.status is None or pipeline.status in {"InProgress", "Stopping"}:
        return
    current = resource.value(pipeline.status, pipeline.execution_id)
    if previous := baseline.compare("status", current):
        severity = "WARNING" if pipeline.status == "Failed" else "INFO"
        context = ChangeContext(
            previous_execution_id=previous.execution_id, current_execution_id=current.execution_id
        )
        changes.append(
            resource.change(
                status_field, "pipeline_result_change", severity, previous, current, context
            )
        )


def derive_changes(snapshots: Iterable[AcceptedSnapshot]) -> list[ObservedChange]:
    """Compare one generation's accepted snapshots in ascending snapshot ID order."""
    baselines = {
        name: _ResourceBaseline()
        for name in ("installer_stack", "configuration_repository", *_PIPELINE_FIELDS)
    }
    changes: list[ObservedChange] = []
    for snapshot in snapshots:
        payload = snapshot.payload
        installer = _ResourceSnapshot(snapshot, payload.installer_stack.observation)
        if installer.advance_presence("installer_stack", baselines["installer_stack"], changes):
            _installer_changes(installer, baselines["installer_stack"], changes)

        repository = _ResourceSnapshot(snapshot, payload.configuration_repository.observation)
        repository_baseline = baselines["configuration_repository"]
        if repository.advance_presence("configuration_repository", repository_baseline, changes):
            if change := _repository_change(
                repository, repository_baseline, payload.configuration_repository
            ):
                changes.append(change)

        for pipeline_field in _PIPELINE_FIELDS:
            pipeline = getattr(payload, pipeline_field)
            resource = _ResourceSnapshot(snapshot, pipeline.observation)
            if resource.advance_presence(pipeline_field, baselines[pipeline_field], changes):
                _pipeline_changes(
                    resource, baselines[pipeline_field], pipeline_field, pipeline, changes
                )
    return changes


def load_snapshots(
    session: Session,
    *,
    customer_id: str | None = None,
    generation_id: str | None = None,
) -> Iterator[AcceptedSnapshot]:
    """Return v2 histories grouped by generation and ordered by snapshot ID."""
    from sqlalchemy import select

    from lza_registry.models import Generation, Snapshot

    query = select(Snapshot).order_by(Snapshot.generation_id, Snapshot.id)
    if customer_id is not None:
        query = query.join(Generation).where(Generation.customer_id == customer_id)
    if generation_id is not None:
        query = query.where(Snapshot.generation_id == generation_id)
    for snapshot in session.scalars(query):
        yield AcceptedSnapshot(
            snapshot_id=snapshot.id,
            received_at=snapshot.received_at,
            payload=SnapshotIntake.model_validate(snapshot.payload),
            generation_id=snapshot.generation_id,
        )


def read_changes_page(
    session: Session,
    *,
    limit: int,
    offset: int,
    generation_id: str | None = None,
    customer_id: str | None = None,
    severity: ChangeSeverity | None = None,
    since: datetime | None = None,
) -> ChangesPage:
    snapshots = load_snapshots(
        session,
        customer_id=customer_id,
        generation_id=generation_id,
    )
    changes = [
        change
        for _, history in groupby(
            snapshots,
            key=lambda snapshot: snapshot.generation_id,
        )
        for change in derive_changes(history)
        if (severity is None or change.severity == severity)
        and (since is None or change.received_at >= since)
    ]
    changes.sort(
        key=lambda change: (change.received_at, change.current_snapshot_id, change.field),
        reverse=True,
    )
    return ChangesPage(items=changes[offset : offset + limit], total=len(changes))
