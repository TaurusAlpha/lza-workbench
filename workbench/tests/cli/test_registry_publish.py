"""Registry publication contracts through the local CLI and a fake HTTP transport."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import httpx2
import pytest
from pydantic import SecretStr

from lza_workbench.infrastructure.aws.errors import ObservationOutcome
from lza_workbench.interfaces.agent import publication
from lza_workbench.interfaces.cli import main
from lza_workbench.status.summary import (
    ConfigurationRepoSummary,
    InstallerStackSummary,
    OverallHealthSummary,
    PipelineSummary,
    RootStatusResult,
)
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
    endpoint = "https://registry.example.test/api/v1/customers/sample/snapshots"

    def respond(request):
        assert request.method == "POST"
        assert str(request.url) == endpoint
        assert request.headers["authorization"] == "Bearer private-token"
        assert request.headers["content-type"] == "application/json"
        assert request.content == b'{"schema_version":2}'
        if code is None:
            raise httpx2.ReadTimeout("private-token", request=request)
        return httpx2.Response(code, json={"detail": "Invalid snapshot private-token"})

    client = httpx2.Client(transport=httpx2.MockTransport(respond))
    monkeypatch.setattr(httpx2, "Client", Mock(return_value=client))
    if error is None:
        publication._send_snapshot(endpoint, '{"schema_version":2}', SecretStr("private-token"))
    else:
        with pytest.raises(error) as exc:
            publication._send_snapshot(endpoint, '{"schema_version":2}', SecretStr("private-token"))
        assert "private-token" not in str(exc.value)
        if code in {409, 422}:
            assert "Invalid snapshot" in str(exc.value)


def test_backend_conflict_has_actionable_customer_generation_guidance(monkeypatch) -> None:
    endpoint = "https://registry.example.test/api/v1/customers/sample/snapshots"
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
        publication._send_snapshot(endpoint, '{"schema_version":2}', SecretStr("private-token"))

    assert "no active generation" in str(exc.value)
    assert "eligible live installer stack observation" in str(exc.value)
    assert "No active generation exists" in str(exc.value)


@pytest.mark.parametrize("account", ["111111111111", "222222222222"])
def test_publish_dry_run_verifies_before_collection(
    initialized_workspace: Path, monkeypatch, capsys, account: str,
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
        workspace_dir=None, customer_name="Sample", lza_version=config.lza.version,
        profile="private-profile", region=config.aws.region, aws_identity=None, aws_error=None,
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
        patch("lza_workbench.infrastructure.aws.session.AwsClientFactory.validate_identity", return_value={"account": account}),
        patch.object(publication, "datetime", FrozenClock),
        patch.object(publication, "get_root_status_workflow", side_effect=collect) as collect_status,
        patch.object(publication, "load_registry_token") as token,
        patch.object(publication, "_send_snapshot") as send,
    ):
        exit_code = main(["registry", "publish", "--dry-run"] if account == config.aws.account_id else ["registry", "publish"])
    output = capsys.readouterr().out
    token.assert_not_called()
    send.assert_not_called()
    if account == config.aws.account_id:
        assert exit_code == 0
        payload = json.loads(output)
        assert payload["schema_version"] == 2
        assert payload["customer_id"] == "sample"
        assert datetime.fromisoformat(
            payload["collection_started_at"].replace("Z", "+00:00")
        ) == collection_started_at
        assert payload["configuration_pipeline"]["observation"]["outcome"] == "ACCESS_DENIED"
        assert "private-profile" not in output
        assert set(collect_status.call_args.kwargs) == {"environment_target", "aws_context"}
        assert events == ["clock", "collect"]
    else:
        assert exit_code == 1
        assert "management account verification failed" in output
        collect_status.assert_not_called()
        assert events == []


def test_publisher_posts_the_v2_snapshot_to_the_customer_endpoint(
    initialized_workspace: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = load_workspace_config(initialized_workspace)
    config.aws.account_id = "111111111111"
    config.registry = RegistryLink(url="https://registry.example.test", customer_id="sample")
    write_workspace_config(initialized_workspace, config)
    monkeypatch.chdir(initialized_workspace)
    now = datetime.now(UTC)
    status = RootStatusResult(
        workspace_dir=None,
        customer_name="Sample",
        lza_version=config.lza.version,
        profile="private-profile",
        region=config.aws.region,
        aws_identity=None,
        aws_error=None,
        installer=InstallerStackSummary(name="AWSAccelerator-InstallerStack"),
        installer_pipeline=PipelineSummary(name="AWSAccelerator-Installer"),
        configuration_repo=ConfigurationRepoSummary(repository_type="codecommit"),
        configuration_pipeline=PipelineSummary(
            name="AWSAccelerator-Pipeline",
            outcome=ObservationOutcome.ACCESS_DENIED,
            last_attempt_at=now + timedelta(seconds=1),
        ),
        health=OverallHealthSummary("unknown", "unknown", "unknown"),
    )
    with (
        patch("lza_workbench.infrastructure.aws.session.AwsClientFactory.validate_identity",
              return_value={"account": "111111111111"}),
        patch.object(publication, "get_root_status_workflow", return_value=status),
        patch.object(publication, "load_registry_token", return_value=SecretStr("private-token")),
        patch.object(publication, "_send_snapshot") as send,
    ):
        publication.publish_workspace_snapshot()

    send.assert_called_once()
    url, snapshot_json, token = send.call_args.args
    snapshot = json.loads(snapshot_json)
    assert url == "https://registry.example.test/api/v1/customers/sample/snapshots"
    assert snapshot["schema_version"] == 2
    assert snapshot["customer_id"] == "sample"
    assert token.get_secret_value() == "private-token"
