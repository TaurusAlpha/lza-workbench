"""Verify worker publication and explicit-target snapshot collection."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import httpx2
import pytest
from pydantic import SecretStr

from lza_workbench.errors import LzaError
from lza_workbench.infrastructure.aws.errors import ObservationOutcome
from lza_workbench.interfaces.agent import publication
from lza_workbench.status.summary import (
    ConfigurationRepoSummary,
    InstallerStackSummary,
    OverallHealthSummary,
    PipelineSummary,
    RootStatusResult,
)
from lza_workbench.workspace.context import load_workspace_context
from lza_workbench.workspace.persistence import load_workspace_config, write_workspace_config
from lza_workbench.workspace.schema import RegistryLink


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (204, None),
        (401, publication.RegistryAuthenticationError),
        (403, publication.RegistryAuthenticationError),
        (404, publication.RegistryCustomerNotFound),
        (409, publication.RegistrySnapshotRejected),
        (422, publication.RegistrySnapshotRejected),
        (503, publication.RegistryUnavailable),
        (302, publication.RegistryUnexpectedResponse),
        (None, publication.RegistryUnavailable),
    ],
)
def test_registry_http_mapping(monkeypatch, code, error):
    endpoint = "https://registry.example.test/api/v1/worker/jobs/example/snapshot"

    def respond(request):
        assert request.method == "POST"
        assert str(request.url) == endpoint
        assert request.headers["authorization"] == "Bearer private-token"
        assert request.headers["x-worker-lease"] == "test-lease"
        assert request.headers["content-type"] == "application/json"
        assert request.content == b'{"schema_version":2}'
        if code is None:
            raise httpx2.ReadTimeout("private-token", request=request)
        return httpx2.Response(code, json={"detail": "Invalid snapshot private-token"})

    client = httpx2.Client(transport=httpx2.MockTransport(respond))
    monkeypatch.setattr(httpx2, "Client", Mock(return_value=client))
    if error is None:
        publication._send_snapshot(
            endpoint, '{"schema_version":2}', SecretStr("private-token"), lease_token="test-lease"
        )
    else:
        with pytest.raises(error) as exc:
            publication._send_snapshot(
                endpoint,
                '{"schema_version":2}',
                SecretStr("private-token"),
                lease_token="test-lease",
            )
        assert "private-token" not in str(exc.value)
        if code in {409, 422}:
            assert "Invalid snapshot" in str(exc.value)


def test_backend_conflict_has_actionable_customer_generation_guidance(monkeypatch) -> None:
    endpoint = "https://registry.example.test/api/v1/worker/jobs/example/snapshot"
    client = httpx2.Client(
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                409,
                json={
                    "detail": (
                        "NO_ACTIVE_GENERATION: No active generation exists and this "
                        "collection has no eligible live stack ID."
                    )
                },
            )
        )
    )
    monkeypatch.setattr(httpx2, "Client", Mock(return_value=client))

    with pytest.raises(publication.RegistrySnapshotRejected) as exc:
        publication._send_snapshot(
            endpoint, '{"schema_version":2}', SecretStr("private-token"), lease_token="test-lease"
        )

    assert "no active generation" in str(exc.value)
    assert "eligible live installer stack observation" in str(exc.value)
    assert "No active generation exists" in str(exc.value)


@pytest.mark.parametrize("account", ["111111111111", "222222222222"])
def test_snapshot_verifies_aws_identity_before_collection(
    initialized_workspace: Path,
    monkeypatch,
    account: str,
) -> None:
    config = load_workspace_config(initialized_workspace)
    config.aws.account_id = "111111111111"
    config.registry = RegistryLink(url="https://registry.example.test", customer_id="sample")
    write_workspace_config(initialized_workspace, config)
    monkeypatch.chdir(initialized_workspace)
    collection_started_at = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    events: list[str] = []

    class FrozenClock:
        @staticmethod
        def now(tz: object) -> datetime:
            events.append("clock")
            return collection_started_at

    status = RootStatusResult(
        workspace_dir=None,
        customer_name="Sample",
        lza_version=config.lza.version,
        profile="private-profile",
        region=config.aws.region,
        aws_identity=None,
        aws_error=None,
        installer=InstallerStackSummary(name="Installer"),
        installer_pipeline=PipelineSummary(name="InstallerPipeline"),
        configuration_repo=ConfigurationRepoSummary(repository_type="codecommit"),
        configuration_pipeline=PipelineSummary(
            name="ConfigPipeline",
            outcome=ObservationOutcome.ACCESS_DENIED,
            last_attempt_at=collection_started_at + timedelta(seconds=1),
        ),
        health=OverallHealthSummary("unknown", "unknown", "unknown"),
    )

    def collect(**kwargs):
        events.append("collect")
        return status

    with (
        patch(
            "lza_workbench.infrastructure.aws.session.AwsClientFactory.validate_identity",
            return_value={"account": account},
        ),
        patch.object(publication, "datetime", FrozenClock),
        patch.object(
            publication, "get_root_status_workflow", side_effect=collect
        ) as collect_status,
    ):
        workspace = load_workspace_context(initialized_workspace, include_state=False)
        if account != config.aws.account_id:
            with pytest.raises(LzaError, match="management account verification failed"):
                publication.collect_snapshot(workspace)
            collect_status.assert_not_called()
            assert events == []
            return
        payload = publication.collect_snapshot(workspace).model_dump(mode="json")
    assert payload["schema_version"] == 2
    assert payload["customer_id"] == "sample"
    assert datetime.fromisoformat(payload["collection_started_at"]) == collection_started_at
    assert payload["configuration_pipeline"]["observation"]["outcome"] == "ACCESS_DENIED"
    assert "private-profile" not in json.dumps(payload)
    assert set(collect_status.call_args.kwargs) == {"environment_target", "aws_context"}
    assert events == ["clock", "collect"]
