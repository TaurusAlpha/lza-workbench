"""Validate snapshot identity and persist accepted snapshots."""

from sqlalchemy.orm import Session

from lza_registry.models import Installation, InstallationStatus, Snapshot
from lza_registry.snapshot_schema import ObservationOutcome, SnapshotIntake


class SnapshotConflictError(Exception):
    pass


def _snapshot_conflict(installation: Installation, body: SnapshotIntake) -> str | None:
    if installation.status == InstallationStatus.CLOSED:
        return "Installation is closed. Register a new installation under the same customer."
    expected_fields = (
        ("installation_id", installation.id, body.installation_id),
        ("customer_id", installation.customer_id, body.customer_id),
        (
            "management_account_id",
            installation.expected_management_account_id,
            body.management_account_id,
        ),
        ("home_region", installation.expected_home_region, body.home_region),
        (
            "installer_stack.name",
            installation.expected_installer_stack_name,
            body.installer_stack.name,
        ),
    )
    for field, expected, received in expected_fields:
        if expected != received:
            return f"{field} mismatch. Expected {expected!r}, received {received!r}."

    if (
        installation.installer_stack_id is not None
        and body.installer_stack.stack_id is not None
        and installation.installer_stack_id != body.installer_stack.stack_id
    ):
        return "Installer stack was recreated. Register a new installation under the same customer."
    return None


def accept_snapshot(
    session: Session, installation_id: str, body: SnapshotIntake
) -> Snapshot | None:
    """Lock the installation while validating identity, binding its stack, and appending history."""
    installation = session.get(Installation, installation_id, with_for_update=True)
    if installation is None:
        return None
    if conflict := _snapshot_conflict(installation, body):
        raise SnapshotConflictError(conflict)

    if (
        installation.installer_stack_id is None
        and body.installer_stack.observation.outcome == ObservationOutcome.OBSERVED
    ):
        installation.installer_stack_id = body.installer_stack.stack_id
    snapshot = Snapshot(installation_id=installation.id, payload=body.model_dump(mode="json"))
    session.add(snapshot)
    session.commit()
    return snapshot
