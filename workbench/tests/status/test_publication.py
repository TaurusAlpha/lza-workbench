"""Contract checks for registry snapshot projection and repository locators."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from lza_workbench.configuration.schema import ConfigurationConfig, ConfigurationRepositoryConfig
from lza_workbench.infrastructure.aws.errors import ObservationOutcome
from lza_workbench.status.publication import (
    PublicationSnapshot,
    RepositoryType,
    normalize_repository_location,
    project_publication_snapshot,
)
from lza_workbench.status.summary import (
    ConfigurationRepoSummary,
    InstallerStackSummary,
    OverallHealthSummary,
    PipelineSummary,
    RootStatusResult,
)
from lza_workbench.workspace.schema import AwsConfig, CustomerConfig, LzaConfig, WorkspaceConfig

_CLOUDFORMATION_STACK_ID = (
    "arn:aws:cloudformation:eu-west-1:123456789012:stack/AWSAccelerator-InstallerStack/stack-id"
)
_OBSERVED_AT = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
_COLLECTION_STARTED_AT = _OBSERVED_AT - timedelta(minutes=1)
_LAST_ATTEMPT_AT = _OBSERVED_AT + timedelta(minutes=1)


def _project_example(repository_value: str) -> PublicationSnapshot:
    config = WorkspaceConfig(
        customer=CustomerConfig(name="Customer A", slug="customer-a"),
        aws=AwsConfig(
            account_id="123456789012",
            region="eu-west-1",
            profile="engineer-private-profile",
            role_arn="arn:aws:iam::123456789012:role/EngineerRole",
        ),
        lza=LzaConfig(version="v1.16.0"),
        configuration=ConfigurationConfig(
            local_path="/Users/publisher/local-checkout",
            repository=ConfigurationRepositoryConfig(type="git", repository=repository_value),
        ),
    )
    status = RootStatusResult(
        workspace_dir=Path("/Users/publisher/private-workspace"),
        customer_name=config.customer.name,
        lza_version=config.lza.version,
        profile=config.aws.profile or "",
        region=config.aws.region,
        aws_identity={"arn": "arn:aws:sts::123456789012:assumed-role/EngineerRole/private-session"},
        aws_error="exception from local caller",
        installer=InstallerStackSummary(
            name="AWSAccelerator-InstallerStack",
            stack_id=_CLOUDFORMATION_STACK_ID,
            deployed_version="v1.15.5",
            status="UPDATE_COMPLETE",
            outcome=ObservationOutcome.OBSERVED,
            observed_at=_OBSERVED_AT,
            last_attempt_at=_OBSERVED_AT,
            exists=True,
        ),
        installer_pipeline=PipelineSummary(
            name="AWSAccelerator-Installer",
            status="Not Deployed",
            outcome=ObservationOutcome.ABSENT,
            observed_at=_OBSERVED_AT,
            last_attempt_at=_OBSERVED_AT,
        ),
        configuration_repo=ConfigurationRepoSummary(
            repository_type="git",
            target=repository_value,
            local_git_branch="private-local-branch",
        ),
        configuration_pipeline=PipelineSummary(
            name="AWSAccelerator-Pipeline",
            status="Failed",
            execution_id="last-config-run",
            outcome=ObservationOutcome.ACCESS_DENIED,
            observed_at=_OBSERVED_AT,
            last_attempt_at=_LAST_ATTEMPT_AT,
            error="raw execution exception",
            failure_summary="raw build failure with customer configuration",
            failed_build_url="https://logs.example.test/?key=private-log-token",
        ),
        health=OverallHealthSummary("Healthy", "Attention Required", "private local health"),
    )
    return project_publication_snapshot(
        customer_id="customer-a",
        collection_started_at=_COLLECTION_STARTED_AT,
        target=config.environment_target,
        status=status,
    )


@pytest.mark.parametrize(
    ("repository_value", "expected_location"),
    [
        (
            "https://publisher:private-password@git.example.test/org/config.git"
            "?access_token=private-query-token#private-fragment",
            "https://git.example.test/org/config.git",
        ),
        ("/Users/publisher/private-repository", None),
    ],
)
def test_publication_snapshot_projects_only_allowed_fields(
    repository_value: str, expected_location: str | None,
) -> None:
    snapshot = _project_example(repository_value)

    assert snapshot.model_dump() == {
        "schema_version": 2,
        "customer_id": "customer-a",
        "collection_started_at": _COLLECTION_STARTED_AT,
        "management_account_id": "123456789012",
        "home_region": "eu-west-1",
        "configured_lza_version": "v1.16.0",
        "deployed_lza_version": "v1.15.5",
        "installer_stack": {
            "name": "AWSAccelerator-InstallerStack",
            "stack_id": _CLOUDFORMATION_STACK_ID,
            "status": "UPDATE_COMPLETE",
            "observation": {
                "outcome": "OBSERVED",
                "observed_at": _OBSERVED_AT,
                "last_attempt_at": _OBSERVED_AT,
            },
        },
        "installer_pipeline": {
            "name": "AWSAccelerator-Installer",
            "execution_id": None,
            "status": "Not Deployed",
            "observation": {
                "outcome": "ABSENT",
                "observed_at": _OBSERVED_AT,
                "last_attempt_at": _OBSERVED_AT,
            },
        },
        "configuration_repository": {
            "type": "git",
            "location": expected_location,
            "observation": {
                "outcome": "NOT_COLLECTED",
                "observed_at": None,
                "last_attempt_at": None,
            },
        },
        "configuration_pipeline": {
            "name": "AWSAccelerator-Pipeline",
            "execution_id": "last-config-run",
            "status": "Failed",
            "observation": {
                "outcome": "ACCESS_DENIED",
                "observed_at": _OBSERVED_AT,
                "last_attempt_at": _LAST_ATTEMPT_AT,
            },
        },
    }
    assert PublicationSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot


def test_publication_snapshot_rejects_extra_fields_and_unsupported_versions() -> None:
    snapshot = _project_example("https://git.example.test/org/config.git")
    payload = snapshot.model_dump(mode="json")

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        PublicationSnapshot.model_validate({**payload, "aws_profile": "private"})

    payload["installer_stack"]["observation"]["error"] = "private"
    with pytest.raises(ValidationError, match="installer_stack.observation.error"):
        PublicationSnapshot.model_validate(payload)

    for unsupported_version in (1, True, "2", 2.0):
        with pytest.raises(ValidationError, match="schema_version"):
            PublicationSnapshot.model_validate(
                {**snapshot.model_dump(), "schema_version": unsupported_version}
            )


def test_observation_timestamp_requirements_match_registry_contract() -> None:
    payload = _project_example("https://git.example.test/org/config.git").model_dump(mode="json")
    payload["installer_stack"]["observation"]["observed_at"] = None
    with pytest.raises(ValidationError, match="require observed_at"):
        PublicationSnapshot.model_validate(payload)

    payload = _project_example("https://git.example.test/org/config.git").model_dump(mode="json")
    payload["configuration_pipeline"]["observation"]["last_attempt_at"] = None
    with pytest.raises(ValidationError, match="require last_attempt_at"):
        PublicationSnapshot.model_validate(payload)


@pytest.mark.parametrize(
    ("repository_type", "value", "expected"),
    [
        ("git", "https://token@git.example.test/org/repo.git?token=secret#frag", "https://git.example.test/org/repo.git"),
        ("git", "ssh://git@git.example.test:2222/org/repo.git", "ssh://git.example.test:2222/org/repo.git"),
        ("git", "git@git.example.test:org/repo.git", "ssh://git.example.test/org/repo.git"),
        ("git", "https://git.example.test/org/%2Fprivate/repo.git", None),
        ("git", "https://git.example.test/org/../repo.git", None),
        ("git", "https://[malformed/repo.git", None),
        ("git", "ssh://localhost/Users/publisher/repo.git", None),
        ("git", "https://127.0.0.1/Users/publisher/repo.git", None),
        ("git", "file:///Users/publisher/repo.git", None),
        ("git", "file:/Users/publisher/repo.git", None),
        ("git", "./org/repo.git", None),
        ("git", "org/repo.git", None),
        ("git", "C:/Users/publisher/repo.git", None),
        ("git", r"C:\Users\publisher\repo.git", None),
        ("git", None, None),
        ("s3", "customer-config-bucket", "s3://customer-config-bucket"),
        ("s3", "s3://user:token@customer-config-bucket/key?X-Amz-Signature=secret#frag", "s3://customer-config-bucket"),
        ("s3", "/Users/publisher/config.zip", None),
        ("codecommit", "customer-config", "customer-config"),
        ("codecommit", "codecommit://local-profile@customer-config", None),
        ("codeconnection", "org/customer-config", "org/customer-config"),
        ("codeconnection", "../customer-config", None),
        ("codeconnection", "name/../../local/path", None),
    ],
)
def test_normalize_repository_location(
    repository_type: RepositoryType, value: str | None, expected: str | None,
) -> None:
    assert normalize_repository_location(repository_type, value) == expected
