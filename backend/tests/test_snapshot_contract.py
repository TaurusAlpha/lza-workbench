"""Verify the current v2 snapshot contract is strict and self-contained."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from lza_registry.snapshot_schema import SnapshotIntake


def snapshot_payload() -> dict:
    now = datetime.now(UTC)
    observed = {
        "outcome": "OBSERVED",
        "observed_at": now.isoformat(),
        "last_attempt_at": now.isoformat(),
    }
    return {
        "schema_version": 2,
        "customer_id": "comm-it-test",
        "collection_started_at": (now - timedelta(minutes=1)).isoformat(),
        "management_account_id": "123456789012",
        "home_region": "eu-west-1",
        "configured_lza_version": "release/v1.14.0",
        "deployed_lza_version": "v1.13.0",
        "installer_stack": {
            "name": "AWSAccelerator-InstallerStack",
            "stack_id": (
                "arn:aws:cloudformation:eu-west-1:123456789012:"
                "stack/AWSAccelerator-InstallerStack/original"
            ),
            "status": "CREATE_COMPLETE",
            "observation": observed,
        },
        "configuration_repository": {
            "type": "git",
            "location": "https://git.example.com/team/config",
            "observation": observed,
        },
        "installer_pipeline": {
            "name": "Installer",
            "execution_id": "exec-1",
            "status": "Succeeded",
            "observation": observed,
        },
        "configuration_pipeline": {
            "name": "Configuration",
            "execution_id": None,
            "status": None,
            "observation": {
                "outcome": "NOT_COLLECTED",
                "observed_at": None,
                "last_attempt_at": None,
            },
        },
    }


def test_snapshot_is_v2_customer_centric() -> None:
    intake = SnapshotIntake.model_validate(snapshot_payload())
    assert intake.schema_version == 2
    assert set(intake.model_dump(mode="json")) == {
        "schema_version",
        "customer_id",
        "collection_started_at",
        "management_account_id",
        "home_region",
        "configured_lza_version",
        "deployed_lza_version",
        "installer_stack",
        "configuration_repository",
        "installer_pipeline",
        "configuration_pipeline",
    }


def test_collection_start_requires_an_offset_aware_timestamp() -> None:
    payload = snapshot_payload()
    del payload["collection_started_at"]
    with pytest.raises(ValidationError, match="collection_started_at"):
        SnapshotIntake.model_validate(payload)

    payload = snapshot_payload()
    payload["collection_started_at"] = "2026-12-01T10:00:00"
    with pytest.raises(ValidationError, match="timezone_aware"):
        SnapshotIntake.model_validate(payload)


@pytest.mark.parametrize("version", [1, "2", True, None])
def test_rejects_non_v2_schema_versions(version: object) -> None:
    with pytest.raises(ValidationError, match="Unsupported schema_version"):
        SnapshotIntake.model_validate(snapshot_payload() | {"schema_version": version})


def test_observed_requires_timestamp_and_forbids_unknown_fields() -> None:
    payload = snapshot_payload()
    payload["installer_stack"]["observation"]["observed_at"] = None
    with pytest.raises(ValidationError, match="require observed_at"):
        SnapshotIntake.model_validate(payload)

    payload = snapshot_payload()
    payload["unlisted_field"] = "unexpected"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        SnapshotIntake.model_validate(payload)
