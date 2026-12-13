"""Registry publication contracts through the local CLI and a fake HTTP transport."""

import json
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
        (404, publication.RegistryInstallationNotFound),
        (409, publication.RegistrySnapshotRejected),
        (422, publication.RegistrySnapshotRejected),
        (503, publication.RegistryUnavailable),
        (302, publication.RegistryUnexpectedResponse),
        (None, publication.RegistryUnavailable),
    ],
)
def test_registry_http_mapping(monkeypatch, code, error):
    endpoint = "https://registry.example.test/api/v1/installations/sample/snapshots"

    def respond(request):
        assert request.method == "POST"
        assert str(request.url) == endpoint
        assert request.headers["authorization"] == "Bearer private-token"
        assert request.headers["content-type"] == "application/json"
        assert request.content == b'{"schema_version":1}'
        if code is None:
            raise httpx2.ReadTimeout("private-token", request=request)
        return httpx2.Response(code, json={"detail": "Invalid snapshot private-token"})

    client = httpx2.Client(transport=httpx2.MockTransport(respond))
    monkeypatch.setattr(httpx2, "Client", Mock(return_value=client))
    if error is None:
        publication._send_snapshot(endpoint, '{"schema_version":1}', SecretStr("private-token"))
    else:
        with pytest.raises(error) as exc:
            publication._send_snapshot(endpoint, '{"schema_version":1}', SecretStr("private-token"))
        assert "private-token" not in str(exc.value)
        if code in {409, 422}:
            assert "Invalid snapshot" in str(exc.value)


@pytest.mark.parametrize("account", ["111111111111", "222222222222"])
def test_publish_dry_run_verifies_before_collection(
    initialized_workspace: Path, monkeypatch, capsys, account: str,
) -> None:
    config = load_workspace_config(initialized_workspace)
    config.aws.account_id = "111111111111"
    config.registry = RegistryLink(url="https://registry.example.test", customer_id="sample", installation_id="one")
    write_workspace_config(initialized_workspace, config)
    monkeypatch.chdir(initialized_workspace)
    status = RootStatusResult(
        workspace_dir=None, customer_name="Sample", lza_version=config.lza.version,
        profile="private-profile", region=config.aws.region, aws_identity=None, aws_error=None,
        installer=InstallerStackSummary(name="Installer"),
        installer_pipeline=PipelineSummary(name="InstallerPipeline"),
        configuration_repo=ConfigurationRepoSummary(repository_type="codecommit"),
        configuration_pipeline=PipelineSummary(name="ConfigPipeline", outcome=ObservationOutcome.ACCESS_DENIED),
        health=OverallHealthSummary("unknown", "unknown", "unknown"),
    )
    with (
        patch("lza_workbench.infrastructure.aws.session.AwsClientFactory.validate_identity", return_value={"account": account}),
        patch.object(publication, "get_root_status_workflow", return_value=status) as collect,
        patch.object(publication, "load_registry_token") as token,
        patch.object(publication, "_send_snapshot") as send,
    ):
        exit_code = main(["registry", "publish", "--dry-run"] if account == config.aws.account_id else ["registry", "publish"])
    output = capsys.readouterr().out
    token.assert_not_called()
    send.assert_not_called()
    if account == config.aws.account_id:
        assert exit_code == 0
        assert json.loads(output)["installation_id"] == "one"
        assert json.loads(output)["configuration_pipeline"]["observation"]["outcome"] == "ACCESS_DENIED"
        assert "private-profile" not in output
        assert set(collect.call_args.kwargs) == {"environment_target", "aws_context"}
    else:
        assert exit_code == 1
        assert "management account verification failed" in output
        collect.assert_not_called()
