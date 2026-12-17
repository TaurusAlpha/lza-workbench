"""Exercise local bindings and the outbound worker without live AWS or registry access."""

import json
from pathlib import Path
from threading import Event
from unittest.mock import patch

import httpx2
import pytest
from pydantic import SecretStr, ValidationError

from lza_workbench.errors import LzaError
from lza_workbench.infrastructure.aws.session import AwsClientFactory
from lza_workbench.interfaces.agent import publication
from lza_workbench.interfaces.cli import main
from lza_workbench.interfaces.worker import config, runner
from lza_workbench.status import observer
from lza_workbench.status.summary import (
    ConfigurationRepoSummary,
    InstallerStackSummary,
    PipelineSummary,
)
from lza_workbench.workspace.persistence import load_workspace_config, write_workspace_config
from lza_workbench.workspace.schema import RegistryLink

URL = "https://registry.example.test"
ACCOUNT = "111111111111"
JOB = {
    "job_id": "d" * 32, "customer_id": "sample", "job_type": "status.publish",
    "job_class": "read_only", "job_schema_version": 1, "lease_token": "a" * 43,
    "lease_expires_at": "2030-01-01T00:00:00Z",
    "expected_management_account_id": ACCOUNT, "expected_home_region": "eu-west-1",
    "expected_installer_stack_name": "AWSAccelerator-InstallerStack",
}


@pytest.fixture
def bound(initialized_workspace, monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    workspace = load_workspace_config(initialized_workspace)
    workspace.aws.account_id = ACCOUNT
    workspace.registry = RegistryLink(url=URL, customer_id="sample")
    write_workspace_config(initialized_workspace, workspace)
    assert main(["worker", "bind", "--workspace-dir", str(initialized_workspace)]) == 0
    return config.load_config()


def assignment(**fields):
    return runner.Assignment.model_validate_json(json.dumps(JOB | fields))


def test_binding(bound, initialized_workspace):
    assert config.config_path().stat().st_mode & 0o777 == 0o600
    assert runner.bound_workspace(bound, assignment()).workspace_dir == initialized_workspace
    config.bind(initialized_workspace)
    assert config.load_config().worker_id == bound.worker_id
    with pytest.raises(LzaError):
        runner.bound_workspace(bound, assignment(customer_id="other"))
    with pytest.raises(publication.AwsContextMismatch):
        runner.bound_workspace(bound, assignment(expected_home_region="us-west-2"))
    bound.customers["sample"].allowed_job_types = []
    with pytest.raises(LzaError):
        runner.bound_workspace(bound, assignment())
    config.config_path().chmod(0o644)
    with pytest.raises(LzaError):
        config.load_config()


@pytest.mark.parametrize("extra", [
    {"job_type": "installer.deploy"}, {"aws_profile": "other"}, {"workspace_dir": "/tmp"},
    {"command": "execute"}, {"job_id": "../claim"}, {"role_arn": "untrusted"},
])
def test_reject_server_overrides(extra):
    with pytest.raises(ValidationError):
        assignment(**extra)


@pytest.mark.parametrize("change", ["url", "customer_id"])
def test_changed_workspace_link(bound, initialized_workspace, change):
    workspace = load_workspace_config(initialized_workspace)
    workspace.registry = RegistryLink(
        url=URL if change == "customer_id" else "https://other.example.test",
        customer_id="other" if change == "customer_id" else "sample",
    )
    write_workspace_config(initialized_workspace, workspace)
    with pytest.raises(LzaError):
        runner.bound_workspace(bound, assignment())


@pytest.mark.parametrize("scenario", ["success", "wrong_account", "lost_lease", "lost_response"])
def test_poll_and_publish(bound, initialized_workspace, scenario):
    stop = Event()
    requests = []
    state = initialized_workspace / ".lza/state.json"
    template = initialized_workspace / "aws-accelerator-installer/AWSAccelerator-InstallerStack.template"
    for path in (state, template):
        path.parent.mkdir(exist_ok=True)
        path.write_text("unchanged")

    def evidence():
        return [(p.stat().st_mtime_ns, p.read_bytes()) for p in (state, template)]

    before = evidence()

    def respond(request):
        action = request.url.path.split("/")[-1]
        body = json.loads(request.content)
        requests.append((action, body))
        if action == "claim":
            assert body["local_customer_ids"] == ["sample"]
            assert body["publish_customer_ids"] == ["sample"]
            stop.set()
            return httpx2.Response(200, json=JOB)
        if scenario == "lost_lease" and len(requests) == 3:
            return httpx2.Response(409)
        if scenario == "lost_response" and action == "complete" and len(requests) == 4:
            raise httpx2.ReadTimeout("Lost completion response", request=request)
        return httpx2.Response(200, json={})

    account = ACCOUNT if scenario != "wrong_account" else "222222222222"
    with (
        httpx2.Client(base_url=URL, transport=httpx2.MockTransport(respond)) as client,
        patch.object(AwsClientFactory, "validate_identity", return_value={"account": account}),
        patch.object(observer, "observe_installer_stack", return_value=InstallerStackSummary(
            name=JOB["expected_installer_stack_name"]
        )) as observe,
        patch.object(observer, "observe_configuration_repository",
                     return_value=ConfigurationRepoSummary(repository_type="codecommit")),
        patch.object(observer, "observe_pipeline_status", return_value=PipelineSummary(name="pipeline")),
        patch.object(runner, "sleep"),
        patch.object(publication, "_send_snapshot") as send,
    ):
        runner.poll(client, bound, SecretStr("private"), stop)
    assert evidence() == before
    assert requests[1] == ("heartbeat", {"lease_token": JOB["lease_token"]})
    if scenario == "lost_response":
        assert requests[-1] == requests[-2] and requests[-1][0] == "complete"
    if scenario in ("success", "lost_response"):
        assert requests[-1][1]["status"] == "succeeded"
        send.assert_called_once()
        assert send.call_args.args[0] == URL + f"/api/v1/worker/jobs/{JOB['job_id']}/snapshot"
        assert json.loads(send.call_args.args[1])["customer_id"] == "sample"
    else:
        send.assert_not_called()
        if scenario == "wrong_account":
            observe.assert_not_called()
            assert requests[-1][1]["error_code"] == "AWS_CONTEXT_MISMATCH"
        else:
            assert [action for action, _ in requests] == ["claim", "heartbeat", "heartbeat"]


def test_register_uses_https_and_preserves_existing_bindings(bound, monkeypatch):
    enroll_token = "lze_" + "a" * 43
    worker_secret = "lzw_" + "b" * 43
    worker_id = "e" * 32

    def respond(request):
        assert str(request.url) == f"{URL}/api/v1/worker/enroll"
        assert "authorization" not in request.headers
        assert json.loads(request.content) == {"enrollment_token": enroll_token}
        return httpx2.Response(200, json={"worker_id": worker_id, "credential": worker_secret})

    client = httpx2.Client(transport=httpx2.MockTransport(respond))
    monkeypatch.setattr(httpx2, "Client", lambda **options: client)
    with pytest.raises(LzaError):
        config.register("http://registry.example.test", enroll_token)
    with pytest.raises(LzaError):
        config.register("https://other.example.test", enroll_token)
    assert config.register(URL, enroll_token) == worker_id
    enrolled = config.load_config()
    assert enrolled.worker_id == worker_id
    assert enrolled.customers == bound.customers
    assert enrolled.credential.get_secret_value() == worker_secret
    assert enroll_token not in config.config_path().read_text()
    assert config.config_path().stat().st_mode & 0o777 == 0o600


def test_idle_poll_reports_without_bindings():
    stop = Event()

    def respond(request):
        payload = json.loads(request.content)
        assert payload["local_customer_ids"] == payload["publish_customer_ids"] == []
        assert "worker_id" not in payload
        stop.set()
        return httpx2.Response(200, content=b"null")

    cfg = config.WorkerConfig(registry_url=URL)
    with httpx2.Client(base_url=URL, transport=httpx2.MockTransport(respond)) as client:
        runner.poll(client, cfg, SecretStr("private"), stop)
