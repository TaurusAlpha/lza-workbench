"""Verify the Workbench publication and independent registry intake contracts agree."""

from datetime import UTC, datetime

import pytest
from lza_workbench.status.publication import PublicationSnapshot
from pydantic import ValidationError

from lza_registry.snapshot_schema import SnapshotIntake


def test_registry_accepts_workbench_snapshot() -> None:
    observed = {"outcome": "OBSERVED", "observed_at": datetime.now(UTC), "last_attempt_at": None}

    def unavailable(outcome: str) -> dict:
        return {"outcome": outcome, "observed_at": None, "last_attempt_at": observed["observed_at"]}

    agent_snapshot = PublicationSnapshot.model_validate(
        {
            "schema_version": 1,
            "customer_id": "comm-it-test",
            "installation_id": "one",
            "management_account_id": "123456789012",
            "home_region": "eu-west-1",
            "configured_lza_version": "release/v1.14.0",
            "deployed_lza_version": "v1.13.0",
            "installer_stack": {
                "name": "AWSAccelerator-InstallerStack",
                "stack_id": None,
                "status": "CREATE_COMPLETE",
                "observation": observed,
            },
            "configuration_repository": {
                "type": "git",
                "location": "https://git.example.com/team/config",
                "observation": unavailable("ACCESS_DENIED"),
            },
            "installer_pipeline": {
                "name": "Installer",
                "execution_id": None,
                "status": None,
                "observation": unavailable("COLLECTION_FAILED"),
            },
            "configuration_pipeline": {
                "name": "Configuration",
                "execution_id": None,
                "status": None,
                "observation": unavailable("ABSENT"),
            },
        }
    )
    intake = SnapshotIntake.model_validate_json(agent_snapshot.model_dump_json())
    assert intake.model_dump(mode="json") == agent_snapshot.model_dump(mode="json")

    payload = agent_snapshot.model_dump(mode="json")
    for model in (payload, payload["installer_stack"], payload["installer_stack"]["observation"]):
        model["extra"] = "unknown"
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            SnapshotIntake.model_validate(payload)
        del model["extra"]
