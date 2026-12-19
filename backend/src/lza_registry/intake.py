"""Validate and append customer-centric v2 snapshots."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from lza_registry.models import Customer, Generation, GenerationStatus, Snapshot
from lza_registry.snapshot_schema import ObservationOutcome, SnapshotIntake

CLOCK_SKEW = timedelta(minutes=5)


class SnapshotConflictError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _validate_scope(customer: Customer, body: SnapshotIntake) -> None:
    if customer.id != body.customer_id:
        raise SnapshotConflictError(
            "CUSTOMER_ID_CONFLICT",
            f"customer_id mismatch. Expected {customer.id!r}, received {body.customer_id!r}.",
        )
    expected = (
        (
            "management_account_id",
            customer.expected_management_account_id,
            body.management_account_id,
        ),
        ("home_region", customer.expected_home_region, body.home_region),
        (
            "installer_stack.name",
            customer.expected_installer_stack_name,
            body.installer_stack.name,
        ),
    )
    for field, expected_value, received in expected:
        if expected_value != received:
            raise SnapshotConflictError(
                "TARGET_IDENTITY_CONFLICT",
                f"{field} mismatch. Expected {expected_value!r}, received {received!r}.",
            )


def validate_collection_start(timestamp: datetime, now: datetime) -> datetime:
    started = _utc(timestamp)
    if started > now + CLOCK_SKEW:
        raise SnapshotConflictError(
            "AMBIGUOUS_CLOCK",
            "collection_started_at is implausibly ahead of the registry clock.",
        )

    return started


def _validate_clock(body: SnapshotIntake, now: datetime) -> datetime:
    started = validate_collection_start(body.collection_started_at, now)
    for resource in (
        body.installer_stack,
        body.configuration_repository,
        body.installer_pipeline,
        body.configuration_pipeline,
    ):
        observation = resource.observation
        for timestamp in (observation.observed_at, observation.last_attempt_at):
            if timestamp is None:
                continue
            evidence = _utc(timestamp)
            if evidence > now + CLOCK_SKEW:
                raise SnapshotConflictError(
                    "AMBIGUOUS_CLOCK",
                    "A resource timestamp is implausibly ahead of the registry clock.",
                )
            if evidence + CLOCK_SKEW < started:
                raise SnapshotConflictError(
                    "AMBIGUOUS_COLLECTION_TIME",
                    "Resource evidence predates collection_started_at beyond "
                    "the supported clock skew.",
                )
    return started


def stack_arn_matches_target(stack_id: str, account_id: str, region: str, stack_name: str) -> bool:
    parts = stack_id.split(":")
    return (
        len(parts) == 6
        and parts[0] == "arn"
        and parts[1].startswith("aws")
        and parts[2] == "cloudformation"
        and parts[3] == region
        and parts[4] == account_id
        and len(parts[5].split("/")) == 3
        and parts[5].startswith(f"stack/{stack_name}/")
        and bool(parts[5].rsplit("/", 1)[-1])
    )


def accept_snapshot(session: Session, customer_id: str, body: SnapshotIntake) -> Snapshot | None:
    """Serialize by customer, validate identity and timing, then append atomically."""
    customer = session.get(Customer, customer_id, with_for_update=True)
    if customer is None:
        return None
    _validate_scope(customer, body)
    started = _validate_clock(body, datetime.now(UTC))

    stack = body.installer_stack
    outcome = stack.observation.outcome
    stack_id = stack.stack_id
    if outcome == ObservationOutcome.OBSERVED:
        if stack_id is None:
            raise SnapshotConflictError(
                "LIVE_OBSERVATION_REQUIRED",
                "OBSERVED installer observations require a stack ID.",
            )
        if not stack_arn_matches_target(
            stack_id,
            customer.expected_management_account_id,
            customer.expected_home_region,
            customer.expected_installer_stack_name,
        ):
            raise SnapshotConflictError(
                "TARGET_IDENTITY_CONFLICT",
                "Observed stack ARN does not match the registered account, region, and stack name.",
            )

    active = resolve_generation(
        session,
        customer_id,
        started=started,
        stack_id=stack_id,
        observed_at=stack.observation.observed_at
        if outcome == ObservationOutcome.OBSERVED
        else None,
    )
    session.flush()
    snapshot = Snapshot(generation_id=active.id, payload=body.model_dump(mode="json"))
    session.add(snapshot)
    session.flush()
    return snapshot


def resolve_generation(
    session: Session,
    customer_id: str,
    *,
    started: datetime,
    stack_id: str | None,
    observed_at: datetime | None,
    check_only: bool = False,
) -> Generation:
    """Resolve live evidence under the caller's customer lock."""
    closed = list(
        session.scalars(
            select(Generation)
            .where(
                Generation.customer_id == customer_id,
                Generation.status == GenerationStatus.CLOSED,
                Generation.installer_stack_id.is_not(None),
            )
            .order_by(Generation.closed_at.desc())
        )
    )
    if observed_at is not None and stack_id is not None:
        for generation in closed:
            if generation.installer_stack_id == stack_id:
                raise SnapshotConflictError(
                    "CLOSED_GENERATION",
                    "Observed stack ID belongs to a closed generation.",
                )

    active = session.scalar(
        select(Generation).where(
            Generation.customer_id == customer_id,
            Generation.status == GenerationStatus.ACTIVE,
        )
    )
    latest_closed = session.scalar(
        select(Generation.closed_at)
        .where(
            Generation.customer_id == customer_id,
            Generation.status == GenerationStatus.CLOSED,
        )
        .order_by(Generation.closed_at.desc())
        .limit(1)
    )
    if latest_closed is not None:
        closed_at = _utc(latest_closed)
        if started <= closed_at + CLOCK_SKEW:
            raise SnapshotConflictError(
                "STALE_GENERATION_OBSERVATION",
                "collection_started_at is not demonstrably later than the latest closure.",
            )

    if (
        active is not None
        and active.opened_by_collection_started_at is not None
        and observed_at is None
        and started < _utc(active.opened_by_collection_started_at)
    ):
        raise SnapshotConflictError(
            "STALE_GENERATION_OBSERVATION",
            "This identity-less collection started before the active generation was opened.",
        )

    if active is None:
        if observed_at is None or stack_id is None:
            raise SnapshotConflictError(
                "NO_ACTIVE_GENERATION",
                "No active generation exists and this collection has no eligible live stack ID.",
            )
        active = Generation(
            id=f"g-{uuid4().hex}",
            customer_id=customer_id,
            status=GenerationStatus.ACTIVE,
            installer_stack_id=stack_id,
            opened_by_collection_started_at=started,
        )
        if not check_only:
            session.add(active)

    if observed_at is not None:
        if active.installer_stack_id is None:
            evidence = _utc(observed_at)
            comparable: datetime | None = None
            for payload in session.scalars(
                select(Snapshot.payload).where(Snapshot.generation_id == active.id)
            ):
                resource = payload.get("installer_stack", {})
                observation = resource.get("observation", {})
                if observation.get("outcome") in ("OBSERVED", "ABSENT"):
                    timestamp = observation.get("observed_at")
                    if timestamp:
                        prior = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                        if comparable is None or _utc(prior) > comparable:
                            comparable = _utc(prior)
            if comparable is not None:
                if evidence <= comparable:
                    raise SnapshotConflictError(
                        "STALE_BINDING_OBSERVATION",
                        "A newer or equally timed comparable installer observation exists.",
                    )
            if not check_only:
                active.installer_stack_id = stack_id
        elif active.installer_stack_id != stack_id:
            raise SnapshotConflictError(
                "STACK_ID_CONFLICT",
                "Observed stack ID differs from the active generation binding.",
            )

    return active
