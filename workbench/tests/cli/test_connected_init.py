"""Exercise connected init with isolated workspaces and read-only AWS fakes."""

import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import httpx2
import pytest
from botocore.exceptions import ClientError
from pydantic import SecretStr

from lza_workbench.configuration.templates import REQUIRED_TEMPLATE_FILES
from lza_workbench.errors import LzaError
from lza_workbench.infrastructure.aws.session import AwsClientFactory
from lza_workbench.interfaces.cli.main import main
from lza_workbench.interfaces.worker import config
from lza_workbench.interfaces.worker.onboarding import external_repository_url
from lza_workbench.workspace.persistence import load_workspace_config, load_workspace_state

ACCOUNT = "123456789012"
REGION = "eu-west-1"
STACK = "AWSAccelerator-InstallerStack"
STACK_ID = f"arn:aws:cloudformation:{REGION}:{ACCOUNT}:stack/{STACK}/sample"
CUSTOMER = "canonical-customer"


@pytest.fixture
def adoption(tmp_path, monkeypatch):
    home = tmp_path / "engineer"
    home.mkdir()
    root = tmp_path / "workspaces"
    root.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    config.save_config(
        config.WorkerConfig(
            registry_url="https://registry.example.test",
            worker_id="a" * 32,
            credential=SecretStr("lzw_" + "b" * 43),
            workspace_root=root,
        )
    )
    aws_calls = []
    requests = []
    controls = SimpleNamespace(deny=False, incomplete=False, conflict=False, profile=None)

    def identity(self):
        aws_calls.append("sts")
        assert self.profile == controls.profile
        return {"account": ACCOUNT}

    def describe_stacks(StackName):
        aws_calls.append("describe_stacks")
        assert StackName == STACK
        return {
            "Stacks": [
                {
                    "StackStatus": "CREATE_COMPLETE",
                    "StackId": STACK_ID,
                    "Parameters": [
                        {"ParameterKey": "ConfigurationRepositoryLocation", "ParameterValue": "s3"},
                        {"ParameterKey": "SomeSecret", "ParameterValue": "****"},
                    ],
                }
            ]
        }

    def get_template(StackName, TemplateStage):
        aws_calls.append("get_template")
        assert StackName == STACK_ID
        return {
            "TemplateBody": {
                "Parameters": {
                    "ConfigurationRepositoryLocation": {"Type": "String"},
                    "SomeSecret": {"Type": "String", "NoEcho": True},
                    "MissingParameter": {"Type": "String"},
                }
            }
        }

    def parameter(Name):
        aws_calls.append("get_parameter")
        return {"Parameter": {"Value": "v1.15.5"}}

    def head_object(**kwargs):
        aws_calls.append("head_object")
        return {"VersionId": "example-version", "ETag": '"example-etag"'}

    def download(bucket, key, path, ExtraArgs):
        aws_calls.append("download_file")
        if controls.deny:
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
        files = REQUIRED_TEMPLATE_FILES[:1] if controls.incomplete else REQUIRED_TEMPLATE_FILES
        with ZipFile(path, "w") as archive:
            for filename in files:
                archive.writestr(filename, "example: value\n")

    clients = {
        "cloudformation": SimpleNamespace(
            describe_stacks=describe_stacks, get_template=get_template
        ),
        "ssm": SimpleNamespace(get_parameter=parameter),
        "s3": SimpleNamespace(head_object=head_object, download_file=download),
    }
    monkeypatch.setattr(AwsClientFactory, "validate_identity", identity)
    monkeypatch.setattr(AwsClientFactory, "get_client", lambda self, service: clients[service])

    def respond(request):
        body = json.loads(request.content)
        assert request.url.path == "/api/v1/worker/onboard"
        assert body == {
            "management_account_id": ACCOUNT,
            "home_region": REGION,
            "installer_stack_name": STACK,
            "installer_stack_id": STACK_ID,
            "check_only": body["check_only"],
            "collection_started_at": body["collection_started_at"],
        }
        requests.append(body["check_only"])
        if controls.conflict:
            return httpx2.Response(409)
        return httpx2.Response(200, json={"customer_id": CUSTOMER})

    client_type = httpx2.Client
    monkeypatch.setattr(
        httpx2, "Client", lambda **kw: client_type(transport=httpx2.MockTransport(respond), **kw)
    )
    return root, controls, requests, aws_calls


@pytest.mark.parametrize(
    ("alias", "profile"), [("North Team", "sso-north"), ("South", "other-profile")]
)
def test_connected_init_downloads_and_binds(adoption, alias, profile, capsys):
    root, controls, requests, aws_calls = adoption
    controls.profile = profile
    assert (
        main(["init", alias, "--connected", "--aws-region", REGION, "--aws-profile", profile]) == 0
    )
    workspace = root / alias.lower().replace(" ", "-")
    metadata = load_workspace_config(workspace)
    state = load_workspace_state(workspace)
    assert metadata.customer.name == alias and metadata.aws.profile == profile
    assert metadata.registry.customer_id == CUSTOMER
    assert state.configuration.sync.artifact_version_id == "example-version"
    assert config.load_config().customers[CUSTOMER].workspace_dir == workspace
    assert "SomeSecret" not in metadata.installer.extra_parameters
    assert "MissingParameter, SomeSecret" in capsys.readouterr().out
    assert requests == [True, False]
    assert aws_calls == [
        "sts",
        "describe_stacks",
        "get_template",
        "get_parameter",
        "sts",
        "head_object",
        "download_file",
        "describe_stacks",
    ]


@pytest.mark.parametrize("case", ["deny", "incomplete", "conflict", "existing"])
def test_failure_does_not_bind_or_replace_workspace(adoption, case):
    root, controls, requests, aws_calls = adoption
    controls.profile = "profile"
    target = root / "existing"
    if case == "existing":
        target.mkdir()
        (target / "keep").write_text("unchanged")
    else:
        setattr(controls, case, True)
    assert (
        main(
            [
                "init",
                "Alias",
                "--connected",
                "--aws-region",
                REGION,
                "--aws-profile",
                "profile",
                "--workspace-dir",
                str(target),
            ]
        )
        == 1
    )
    assert config.load_config().customers == {}
    if case == "existing":
        assert (target / "keep").read_text() == "unchanged"
        assert not requests and not aws_calls
    else:
        assert not target.exists()
        assert requests == [True]


def test_standalone_init_never_calls_registry(adoption):
    root, _, requests, aws_calls = adoption
    assert (
        main(
            ["init", "Standalone", "--workspace-dir", str(root / "standalone"), "--skip-aws-check"]
        )
        == 0
    )
    assert load_workspace_config(root / "standalone").registry is None
    assert not requests and not aws_calls


def test_external_repository_url_requires_matching_credential_free_locator():
    url = "ssh://git@github.example.test/team/config.git"
    assert external_repository_url(url, "team", "config") == url
    for incorrect in (
        None,
        "file:///team/config",
        "https://github.example.test/other/config",
        "https://user:synthetic@github.example.test/team/config",
    ):
        with pytest.raises(LzaError):
            external_repository_url(incorrect, "team", "config")
