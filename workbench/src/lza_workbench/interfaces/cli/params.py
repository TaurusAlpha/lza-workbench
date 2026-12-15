"""Typer parameter declarations.

Define CLI names, aliases, help text, callbacks, and parameter types here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from lza_workbench import __version__


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"lza {__version__}")
        raise typer.Exit()


Version = Annotated[
    bool,
    typer.Option(
        "--version",
        "-v",
        callback=_version_callback,
        is_eager=True,
        help="Show the CLI version and exit.",
    ),
]

AwsAuthType = Annotated[
    str,
    typer.Option(
        "--aws-auth-type", help="AWS authentication type for the workspace (default: profile)."
    ),
]

AwsProfile = Annotated[
    str,
    typer.Option("--aws-profile", help="AWS profile for the workspace."),
]

AwsRoleArn = Annotated[
    str,
    typer.Option("--aws-role-arn", help="AWS IAM role ARN for the workspace."),
]


AwsRegion = Annotated[
    str,
    typer.Option("--aws-region", help="AWS region for the workspace."),
]

PrimeCredentials = Annotated[
    bool,
    typer.Option(
        "--prime-credentials",
        help="Use prime credentials for AWS operations. Used when opt-region is configured.",
    ),
]


LzaVersion = Annotated[
    str | None,
    typer.Option("--lza-version", help="LZA version for the workspace."),
]

DryRun = Annotated[
    bool,
    typer.Option("--dry-run", help="Show planned actions without making changes."),
]

AllowConcurrent = Annotated[
    bool,
    typer.Option(
        "--allow-concurrent",
        help="Start a new execution even when the selected pipeline is already in progress.",
    ),
]

CustomerName = Annotated[
    str,
    typer.Argument(help="Customer name used for the workspace."),
]

ImportWorkspaceDir = Annotated[
    Path,
    typer.Argument(help="Existing workspace directory; use . for the current directory."),
]

ImportCustomerName = Annotated[
    str | None,
    typer.Option("--customer-name", help="Customer name stored in workspace metadata."),
]

WorkspaceDir = Annotated[
    Path | None,
    typer.Option(
        "--workspace-dir",
        help="Customer workspace directory.",
    ),
]

UiWorkspaceDir = Annotated[
    Path | None,
    typer.Option(
        "--workspace-dir",
        help="Workspace directory to display (defaults to the current directory).",
    ),
]

UiHost = Annotated[
    str,
    typer.Option("--host", help="Local server host."),
]

UiPort = Annotated[
    int,
    typer.Option("--port", min=1, max=65535, help="Local server port."),
]

NoBrowser = Annotated[
    bool,
    typer.Option("--no-browser", help="Do not open the Overview page."),
]

UiDev = Annotated[
    bool,
    typer.Option("--dev", help="Enable development mode with automatic reload and live browser refresh."),
]

Force = Annotated[
    bool,
    typer.Option("--force", help="Reinitialize generated files in an existing workspace."),
]

ConfigPushForce = Annotated[
    bool,
    typer.Option(
        "--force",
        help="Allow an imported S3 workspace to overwrite unverified remote configuration.",
    ),
]

Repair = Annotated[
    bool,
    typer.Option("--repair", help="Repair missing, partial, or corrupted workspace metadata."),
]

SkipAwsCheck = Annotated[
    bool,
    typer.Option("--skip-aws-check", help="Skip STS caller identity validation."),
]

InstallerStackName = Annotated[
    str | None,
    typer.Option(
        "--installer-stack-name",
        "--stack-name",
        help="CloudFormation installer stack name (default: AWSAccelerator-InstallerStack).",
    ),
]

LzaConfigDir = Annotated[
    Path | None,
    typer.Option(
        "--lza-config-dir",
        help="Path to the existing LZA configuration directory (aws-accelerator-config).",
    ),
]

Extract = Annotated[
    bool,
    typer.Option(
        "--extract/--no-extract",
        help="Extract downloaded configuration archives in workspace.",
    ),
]

ExecutePipeline = Annotated[
    bool,
    typer.Option(
        "--execute-pipeline",
        help="Trigger LZA CodePipeline execution after config upload.",
    ),
]

WatchPipeline = Annotated[
    bool,
    typer.Option(
        "--watch-pipeline",
        help="Monitor LZA CodePipeline execution until completion.",
    ),
]

SyncState = Annotated[
    bool,
    typer.Option(
        "--sync-state",
        help="Synchronize .lza/state.json with live AWS installer state.",
    ),
]

SyncConfig = Annotated[
    bool,
    typer.Option(
        "--sync-config",
        help="Synchronize lza-workspace.yaml with deployed CloudFormation installer configuration.",
    ),
]

ManagementAccountEmail = Annotated[
    str | None,
    typer.Option(
        "--management-account-email",
        "-m",
        help="Management (primary) account email address.",
    ),
]

LogArchiveAccountEmail = Annotated[
    str | None,
    typer.Option(
        "--log-archive-account-email",
        "-l",
        help="Log Archive account email address.",
    ),
]

AuditAccountEmail = Annotated[
    str | None,
    typer.Option(
        "--audit-account-email",
        "-a",
        help="Security Audit account email address.",
    ),
]

AcceleratorPrefix = Annotated[
    str | None,
    typer.Option(
        "--accelerator-prefix",
        help="Prefix value for accelerator deployed resources (default: AWSAccelerator).",
    ),
]

ConfigTemplate = Annotated[
    str | None,
    typer.Option(
        "--template",
        "-t",
        help="Packaged configuration template name or path.",
    ),
]

NoWatch = Annotated[
    bool,
    typer.Option(
        "--no-watch",
        help="Do not wait for pipeline execution to complete.",
    ),
]

PipelineName = Annotated[
    str | None,
    typer.Option(
        "--pipeline-name",
        "-p",
        help="Name of the LZA CodePipeline to execute or monitor.",
    ),
]

ExecutionId = Annotated[
    str | None,
    typer.Option(
        "--execution-id",
        "-e",
        help="Specific pipeline execution ID to monitor.",
    ),
]

PollInterval = Annotated[
    int | None,
    typer.Option(
        "--poll-interval",
        help="Interval in seconds between pipeline status checks.",
    ),
]

Verbose = Annotated[
    bool,
    typer.Option(
        "--verbose",
        "-v",
        help="Show detailed execution breakdown and diagnostic output.",
    ),
]

UninstallRegions = Annotated[
    str | None,
    typer.Option(
        "--regions",
        help="Comma-separated list of target AWS regions (default: enabledRegions from global-config.yaml).",
    ),
]

UninstallAllRegions = Annotated[
    bool,
    typer.Option(
        "--all-regions",
        help="Target all active AWS regions.",
    ),
]

UninstallAccounts = Annotated[
    str | None,
    typer.Option(
        "--accounts",
        help="Comma-separated list of target AWS account IDs or names to filter.",
    ),
]

AssumeRoleName = Annotated[
    str,
    typer.Option(
        "--assume-role-name",
        help="IAM role name to assume in member accounts.",
    ),
]

ProfilesFile = Annotated[
    str | None,
    typer.Option(
        "--profiles-file",
        help="Path to JSON/YAML file mapping profiles and accounts.",
    ),
]

DeleteS3Buckets = Annotated[
    bool,
    typer.Option(
        "--delete-s3-buckets",
        help="Empty and delete all LZA-managed Amazon S3 buckets.",
    ),
]

DeleteRetainedResources = Annotated[
    bool,
    typer.Option(
        "--delete-retained-resources",
        help="Force-delete resources configured with CloudFormation DeletionPolicy: Retain.",
    ),
]

SkipInstaller = Annotated[
    bool,
    typer.Option(
        "--skip-installer",
        help="Skip deletion of AWSAccelerator-InstallerStack.",
    ),
]

SkipPipeline = Annotated[
    bool,
    typer.Option(
        "--skip-pipeline",
        help="Skip deletion of AWSAccelerator-PipelineStack.",
    ),
]

AllowIncompleteDiscovery = Annotated[
    bool,
    typer.Option(
        "--allow-incomplete-discovery",
        help="Proceed with uninstallation even when resource discovery reported failures or skipped scopes.",
    ),
]

PlanDigest = Annotated[
    str | None,
    typer.Option(
        "--plan-digest",
        help="Expected SHA-256 plan digest from a prior preview; abort if the derived plan differs.",
    ),
]

