"""Tests for workspace import workflow."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from lza_workbench.configuration.git import init_git_repository, set_git_remote_url
from lza_workbench.configuration.templates import resolve_template_source
from lza_workbench.errors import LzaError
from lza_workbench.installer.plan import plan_installer_workflow
from lza_workbench.workspace.import_workspace import (
    ImportWorkspaceRequest,
    WorkspaceImportResult,
    apply_workspace_import,
    import_workspace_workflow,
    prepare_workspace_import,
    resolve_import_paths,
)
from lza_workbench.workspace.persistence import write_workspace_config
from lza_workbench.workspace.schema import (
    AwsConfig,
    CustomerConfig,
    LzaConfig,
    WorkspaceConfig,
)


def _copy_default_templates(config_dir: Path) -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    template = resolve_template_source("default")
    for f in template.config_dir.glob("*.yaml"):
        shutil.copy(f, config_dir / f.name)


def test_resolve_import_paths_accepts_explicit_configuration_directory(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "workspace"
    config_dir = workspace_dir / "customer-config"
    _copy_default_templates(config_dir)

    resolved_workspace, resolved_config = resolve_import_paths(
        workspace_dir=workspace_dir,
        config_dir=config_dir,
    )

    assert resolved_workspace == workspace_dir
    assert resolved_config == config_dir


def test_import_workspace_workflow_dry_run(tmp_path: Path) -> None:
    ws_dir = tmp_path / "existing-ws"
    config_dir = ws_dir / "aws-accelerator-config"
    _copy_default_templates(config_dir)

    result = import_workspace_workflow(
        workspace_dir=ws_dir,
        customer_name="Existing Customer",
        aws_profile="existing-root",
        aws_region="us-east-1",
        lza_version="v1.16.0",
        dry_run=True,
        skip_aws_check=True,
    )
    assert isinstance(result, WorkspaceImportResult)
    assert result.dry_run is True
    assert result.workspace_dir == ws_dir
    assert result.config.customer.name == "Existing Customer"
    assert not (ws_dir / "lza-workspace.yaml").exists()


def test_import_workspace_workflow_execution(tmp_path: Path) -> None:
    ws_dir = tmp_path / "existing-ws"
    config_dir = ws_dir / "aws-accelerator-config"
    _copy_default_templates(config_dir)

    result = import_workspace_workflow(
        workspace_dir=ws_dir,
        customer_name="Existing Customer",
        aws_profile="existing-root",
        aws_region="us-east-1",
        lza_version="v1.16.0",
        dry_run=False,
        skip_aws_check=True,
    )
    assert isinstance(result, WorkspaceImportResult)
    assert result.dry_run is False
    assert (ws_dir / "lza-workspace.yaml").is_file()
    assert (ws_dir / ".lza" / "state.json").is_file()
    assert result.state.configuration.sync.files_count is not None
    assert result.state.configuration.sync.files_count > 0


def test_prepare_workspace_import_is_read_only_until_applied(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "prepared-ws"
    _copy_default_templates(workspace_dir / "aws-accelerator-config")

    preparation = prepare_workspace_import(
        ImportWorkspaceRequest(
            workspace_dir=workspace_dir,
            customer_name="Prepared Customer",
            aws_profile="prepared-root",
            aws_region="us-east-1",
            lza_version="v1.16.0",
            skip_aws_check=True,
        )
    )

    assert preparation.result.affected_paths
    assert not (workspace_dir / "lza-workspace.yaml").exists()
    assert not (workspace_dir / ".lza" / "state.json").exists()

    result = apply_workspace_import(preparation)

    assert result.config.customer.name == "Prepared Customer"
    assert (workspace_dir / "lza-workspace.yaml").is_file()
    assert (workspace_dir / ".lza" / "state.json").is_file()


def test_import_workspace_with_git_provenance(tmp_path: Path) -> None:
    ws_dir = tmp_path / "git-ws"
    config_dir = ws_dir / "aws-accelerator-config"
    _copy_default_templates(config_dir)

    # Initialize Git repository in config_dir with CodeCommit remote
    init_git_repository(config_dir)
    set_git_remote_url(
        config_dir,
        "origin",
        "https://git-codecommit.eu-west-1.amazonaws.com/v1/repos/customer-lza-config",
    )

    result = import_workspace_workflow(
        workspace_dir=ws_dir,
        customer_name="Git Customer",
        aws_profile="git-root",
        aws_region="eu-west-1",
        lza_version="v1.16.0",
        dry_run=False,
        skip_aws_check=True,
    )
    assert result.provenance is not None
    assert result.provenance.repo_type == "codecommit"
    assert result.provenance.repo_name == "customer-lza-config"
    assert result.config.configuration.template.source == "git"
    assert result.config.configuration.template.repository == "https://git-codecommit.eu-west-1.amazonaws.com/v1/repos/customer-lza-config"
    assert result.config.configuration.repository.type == "codecommit"
    assert result.config.configuration.repository.repository_name == "customer-lza-config"


def test_import_workspace_with_corrupted_yaml_fails(tmp_path: Path) -> None:
    ws_dir = tmp_path / "broken-yaml-ws"
    config_dir = ws_dir / "aws-accelerator-config"
    _copy_default_templates(config_dir)
    (config_dir / "network-config.yaml").write_text("invalid: [broken\n", encoding="utf-8")

    with pytest.raises(LzaError, match="Invalid YAML syntax in 'network-config.yaml'"):
        import_workspace_workflow(
            workspace_dir=ws_dir,
            customer_name="Broken Customer",
            skip_aws_check=True,
        )


def test_import_workspace_partial_metadata_requires_repair_or_force(tmp_path: Path) -> None:
    ws_dir = tmp_path / "partial-ws"
    config_dir = ws_dir / "aws-accelerator-config"
    _copy_default_templates(config_dir)

    config = WorkspaceConfig(
        customer=CustomerConfig(name="Partial Customer", slug="partial-customer"),
        aws=AwsConfig(profile="partial-root", region="us-east-1"),
        lza=LzaConfig(version="v1.16.0"),
    )
    write_workspace_config(ws_dir, config)
    # state.json is deliberately not written

    with pytest.raises(LzaError, match="partial metadata.*--repair"):
        import_workspace_workflow(
            workspace_dir=ws_dir,
            customer_name="Partial Customer",
            skip_aws_check=True,
        )

    # Now with repair=True
    result = import_workspace_workflow(
        workspace_dir=ws_dir,
        customer_name="Partial Customer",
        repair=True,
        skip_aws_check=True,
    )
    assert result.repaired is True
    assert (ws_dir / ".lza" / "state.json").is_file()


def test_import_workspace_live_aws_discovery(tmp_path: Path) -> None:
    from unittest.mock import MagicMock, patch

    ws_dir = tmp_path / "live-aws-ws"
    config_dir = ws_dir / "aws-accelerator-config"
    _copy_default_templates(config_dir)

    stack_id = (
        "arn:aws:cloudformation:eu-west-1:123456789012:stack/AWSAccelerator-InstallerStack/abc"
    )
    mock_cfn = MagicMock()
    mock_cfn.describe_stacks.return_value = {
        "Stacks": [
            {
                "StackName": "AWSAccelerator-InstallerStack",
                "StackId": stack_id,
                "StackStatus": "UPDATE_COMPLETE",
                "Parameters": [
                    {
                        "ParameterKey": "ManagementAccountEmail",
                        "ParameterValue": "mgmt@example.com",
                    },
                    {"ParameterKey": "LogArchiveAccountEmail", "ParameterValue": "log@example.com"},
                    {"ParameterKey": "AuditAccountEmail", "ParameterValue": "audit@example.com"},
                    {"ParameterKey": "RepositorySource", "ParameterValue": "codecommit"},
                    {"ParameterKey": "RepositoryBranchName", "ParameterValue": "release/v1.15.5"},
                    {
                        "ParameterKey": "ConfigurationRepositoryLocation",
                        "ParameterValue": "codecommit",
                    },
                    {"ParameterKey": "EnableApprovalStage", "ParameterValue": "Yes"},
                ],
            }
        ]
    }
    mock_cfn.get_parameter.return_value = {"Parameter": {"Value": "1.15.5"}}
    mock_cfn.get_template.return_value = {
        "TemplateBody": '{"Description": "Imported installer", "Parameters": {}}'
    }

    with (
        patch("lza_workbench.infrastructure.aws.session.AwsClientFactory.validate_identity") as mock_val,
        patch(
            "lza_workbench.infrastructure.aws.session.AwsClientFactory.get_client",
            return_value=mock_cfn,
        ),
    ):
        mock_val.return_value = {
            "account": "123456789012",
            "arn": "arn:aws:iam::123456789012:user/admin",
        }
        result = import_workspace_workflow(
            workspace_dir=ws_dir,
            customer_name="Live Customer",
            aws_profile="live-root",
            aws_region="eu-west-1",
            skip_aws_check=False,
        )

    assert result.installer_discovered is True
    assert result.discovered_stack_status == "AWSAccelerator-InstallerStack (UPDATE_COMPLETE)"
    assert result.config.installer.options.management_account_email == "mgmt@example.com"
    assert result.config.installer.options.log_archive_account_email == "log@example.com"
    assert result.config.installer.options.audit_account_email == "audit@example.com"
    assert result.config.installer.options.enable_approval_stage is True
    assert result.config.installer.source_code.repository_type == "codecommit"
    assert result.config.configuration.repository.type == "codecommit"
    assert result.state.installer.observation is not None
    assert result.state.installer.observation.stack_id == stack_id
    assert result.state.installer.observation.stack_status == "UPDATE_COMPLETE"
    assert result.state.installer.observation.deployed_version == "v1.15.5"
    assert result.state.installer.template.version == "v1.15.5"
    assert result.state.workspace.imported is True
    assert result.state.workspace.imported_at is not None
    assert len(result.recommendations) > 0


def test_import_workspace_live_aws_discovery_s3_repository(tmp_path: Path) -> None:
    from unittest.mock import MagicMock, patch

    ws_dir = tmp_path / "live-s3-ws"
    config_dir = ws_dir / "aws-accelerator-config"
    _copy_default_templates(config_dir)

    stack_id = (
        "arn:aws:cloudformation:eu-west-1:123456789012:stack/AWSAccelerator-InstallerStack/abc"
    )
    mock_cfn = MagicMock()
    mock_cfn.describe_stacks.return_value = {
        "Stacks": [
            {
                "StackName": "AWSAccelerator-InstallerStack",
                "StackId": stack_id,
                "StackStatus": "UPDATE_COMPLETE",
                "Parameters": [
                    {"ParameterKey": "ConfigurationRepositoryLocation", "ParameterValue": "s3"},
                    {"ParameterKey": "RepositorySource", "ParameterValue": "s3"},
                    {"ParameterKey": "RepositoryBranchName", "ParameterValue": "release/v1.12.3"},
                    {
                        "ParameterKey": "RepositoryBucketName",
                        "ParameterValue": "s3-aws-accelerator-source-123456789012",
                    },
                    {"ParameterKey": "RepositoryBucketObject", "ParameterValue": "lza-v1.15.5.zip"},
                    {
                        "ParameterKey": "ManagementAccountEmail",
                        "ParameterValue": "mgmt@example.com",
                    },
                    {
                        "ParameterKey": "LogArchiveAccountEmail",
                        "ParameterValue": "log@example.com",
                    },
                    {
                        "ParameterKey": "AuditAccountEmail",
                        "ParameterValue": "audit@example.com",
                    },
                ],
            }
        ]
    }
    mock_cfn.get_parameter.return_value = {"Parameter": {"Value": "1.15.5"}}
    mock_cfn.get_template.return_value = {
        "TemplateBody": '{"Description": "Imported S3 installer", "Parameters": {}}'
    }

    with (
        patch("lza_workbench.infrastructure.aws.session.AwsClientFactory.validate_identity") as mock_val,
        patch(
            "lza_workbench.infrastructure.aws.session.AwsClientFactory.get_client",
            return_value=mock_cfn,
        ),
    ):
        mock_val.return_value = {
            "account": "123456789012",
            "arn": "arn:aws:iam::123456789012:user/admin",
        }
        result = import_workspace_workflow(
            workspace_dir=ws_dir,
            customer_name="S3 Customer",
            aws_profile="s3-root",
            aws_region="eu-west-1",
            skip_aws_check=False,
        )

    assert result.installer_discovered is True
    assert result.config.lza.version == "v1.15.5"
    assert result.state.installer.template.version == "v1.15.5"
    assert result.config.installer.source_code.repository_type == "s3"
    assert result.config.installer.source_code.bucket == "s3-aws-accelerator-source-123456789012"
    assert result.config.installer.source_code.key == "lza-v1.15.5.zip"
    assert result.config.installer.stack_template.source == "local"
    assert result.config.installer.stack_template.path == (
        "aws-accelerator-installer/AWSAccelerator-InstallerStack.template"
    )

    with (
        patch("lza_workbench.infrastructure.aws.session.AwsClientFactory.validate_identity") as mock_val,
        patch("lza_workbench.infrastructure.aws.session.AwsClientFactory.get_client") as mock_client,
    ):
        mock_val.return_value = {
            "account": "123456789012",
            "arn": "arn:aws:iam::123456789012:user/admin",
        }
        mock_client.return_value = MagicMock()
        plan = plan_installer_workflow(target_dir=ws_dir, dry_run=True)

    assert plan.config.installer.source_code.repository_type == "s3"
    assert result.config.configuration.repository.type == "s3"
    assert (
        result.config.configuration.repository.bucket
        == "aws-accelerator-config-123456789012-eu-west-1"
    )
    assert any("lza config download" in rec for rec in result.recommendations)


def test_apply_workspace_import_preserves_existing_installer_deployment(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta
    from unittest.mock import MagicMock, patch

    from lza_workbench.installer.state import (
        InstallerDeploymentRecord,
        InstallerStackObservation,
    )
    from lza_workbench.workspace.persistence import load_workspace_state, write_workspace_state
    from lza_workbench.workspace.schema import WorkspaceState

    ws_dir = tmp_path / "preserve-deploy-ws"
    config_dir = ws_dir / "aws-accelerator-config"
    _copy_default_templates(config_dir)

    stack_id = "arn:aws:cloudformation:eu-west-1:123456789012:stack/AWSAccelerator-InstallerStack/old"
    mock_cfn = MagicMock()
    mock_cfn.describe_stacks.return_value = {
        "Stacks": [
            {
                "StackName": "AWSAccelerator-InstallerStack",
                "StackId": stack_id,
                "StackStatus": "UPDATE_COMPLETE",
                "Parameters": [
                    {"ParameterKey": "ManagementAccountEmail", "ParameterValue": "mgmt@example.com"},
                    {"ParameterKey": "LogArchiveAccountEmail", "ParameterValue": "log@example.com"},
                    {"ParameterKey": "AuditAccountEmail", "ParameterValue": "audit@example.com"},
                ],
            }
        ]
    }
    mock_cfn.get_parameter.return_value = {"Parameter": {"Value": "1.15.5"}}
    mock_cfn.get_template.return_value = {
        "TemplateBody": '{"Description": "Imported installer", "Parameters": {}}'
    }

    discovered_at = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    with (
        patch("lza_workbench.infrastructure.aws.session.AwsClientFactory.validate_identity") as mock_val,
        patch(
            "lza_workbench.infrastructure.aws.session.AwsClientFactory.get_client",
            return_value=mock_cfn,
        ),
        patch("lza_workbench.installer.state.datetime", wraps=datetime) as installer_clock,
    ):
        installer_clock.now.return_value = discovered_at
        mock_val.return_value = {
            "account": "123456789012",
            "arn": "arn:aws:iam::123456789012:user/admin",
        }
        preparation = prepare_workspace_import(
            ImportWorkspaceRequest(
                workspace_dir=ws_dir,
                customer_name="Deploy Customer",
                aws_profile="deploy-root",
                aws_region="eu-west-1",
                skip_aws_check=False,
            )
        )

    discovered_observation = preparation.result.state.installer.observation
    assert discovered_observation is not None
    assert discovered_observation.observed_at == discovered_at

    # Simulate a deployment recorded between discovery and apply.
    t_newer = discovered_at + timedelta(hours=1)
    state = WorkspaceState.from_config(preparation.result.config)
    state.installer.last_deployment = InstallerDeploymentRecord(
        operation="DEPLOY",
        stack_name="AWSAccelerator-InstallerStack",
        stack_id="arn:aws:cloudformation:eu-west-1:123456789012:stack/AWSAccelerator-InstallerStack/newer",
        status="UPDATE_COMPLETE",
        template_version="v1.16.0",
        template_digest="new-digest-abc",
        recorded_at=t_newer,
    )
    state.installer.observation = InstallerStackObservation(
        account_id="123456789012",
        stack_name="AWSAccelerator-InstallerStack",
        stack_id="arn:aws:cloudformation:eu-west-1:123456789012:stack/AWSAccelerator-InstallerStack/newer",
        stack_status="UPDATE_COMPLETE",
        deployed_version="v1.16.0",
        observed_at=t_newer,
    )
    state.installer.template.version = "v1.16.0"
    state.installer.template.digest = "new-digest-abc"
    state.installer.template.downloaded_at = t_newer
    (ws_dir / ".lza").mkdir(parents=True, exist_ok=True)
    write_workspace_state(ws_dir, state)

    apply_workspace_import(preparation)

    final_state = load_workspace_state(ws_dir)
    assert final_state.installer.last_deployment is not None
    assert final_state.installer.last_deployment.recorded_at == t_newer
    assert final_state.installer.last_deployment.template_version == "v1.16.0"
    # Newer observation and template baseline are preserved
    assert final_state.installer.observation is not None
    assert final_state.installer.observation.observed_at == t_newer
    assert final_state.installer.observation.deployed_version == "v1.16.0"
    assert final_state.installer.template.digest == "new-digest-abc"
    assert final_state.installer.template.version == "v1.16.0"
    assert final_state.installer.template.downloaded_at == t_newer
