"""LZA Workbench command-line interface.

Define the CLI entrypoint and command registrations for workspace management.
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.markup import escape

from lza_workbench.errors import LzaError
from lza_workbench.interfaces.agent.publication import (
    RegistrySnapshotRejected,
    publish_workspace_snapshot,
)
from lza_workbench.interfaces.cli import params
from lza_workbench.interfaces.cli.configuration import (
    config_deploy_command as run_cli_deploy_config,
)
from lza_workbench.interfaces.cli.configuration import (
    config_init_command as run_cli_init_config,
)
from lza_workbench.interfaces.cli.configuration import (
    config_pull_command as run_cli_pull_config,
)
from lza_workbench.interfaces.cli.configuration import (
    config_push_command as run_cli_push_config,
)
from lza_workbench.interfaces.cli.installer import (
    installer_deploy_command as run_cli_installer_deploy,
)
from lza_workbench.interfaces.cli.installer import (
    installer_import_command as run_cli_installer_import,
)
from lza_workbench.interfaces.cli.installer import (
    installer_init_command as run_cli_installer_init,
)
from lza_workbench.interfaces.cli.installer import (
    installer_plan_command as run_cli_installer_plan,
)
from lza_workbench.interfaces.cli.output import print_error
from lza_workbench.interfaces.cli.pipeline import (
    pipeline_start_command as run_cli_pipeline_start,
)
from lza_workbench.interfaces.cli.pipeline import (
    pipeline_watch_command as run_cli_pipeline_watch,
)
from lza_workbench.interfaces.cli.status import (
    status_config_command as run_cli_status_config,
)
from lza_workbench.interfaces.cli.status import (
    status_installer_command as run_cli_status_installer,
)
from lza_workbench.interfaces.cli.status import (
    status_root_command as run_cli_status_root,
)
from lza_workbench.interfaces.cli.uninstall import (
    uninstall_command as run_cli_uninstall,
)
from lza_workbench.interfaces.cli.workspace import (
    workspace_import_command as run_cli_workspace_import,
)
from lza_workbench.interfaces.cli.workspace import (
    workspace_init_command as run_cli_workspace_init,
)
from lza_workbench.interfaces.worker.config import bind, register
from lza_workbench.interfaces.worker.onboarding import onboard_workspace
from lza_workbench.interfaces.worker.runner import run_worker

app = typer.Typer(
    help="LZA Workbench CLI",
    no_args_is_help=True,
    add_completion=False,
)

config_app = typer.Typer(
    help="Manage LZA configuration.",
    no_args_is_help=True,
)

installer_app = typer.Typer(
    help="Manage LZA installer stack.",
    no_args_is_help=True,
)

pipeline_app = typer.Typer(
    help="Manage LZA pipeline executions.",
    no_args_is_help=True,
)

status_app = typer.Typer(
    help="Show status of workspace components.",
    no_args_is_help=False,
    invoke_without_command=True,
)


@installer_app.command("init")
def installer_init_command(
    management_account_email: params.ManagementAccountEmail = None,
    log_archive_account_email: params.LogArchiveAccountEmail = None,
    audit_account_email: params.AuditAccountEmail = None,
    accelerator_prefix: params.AcceleratorPrefix = None,
    dry_run: params.DryRun = False,
    no_save: bool = typer.Option(False, "--no-save", help="Do not save accepted parameters."),
) -> None:
    """Collect and persist installer configuration from the selected template."""
    run_cli_installer_init(
        management_account_email=management_account_email,
        log_archive_account_email=log_archive_account_email,
        audit_account_email=audit_account_email,
        accelerator_prefix=accelerator_prefix,
        dry_run=dry_run,
        no_save=no_save,
        interactive=_is_interactive(),
    )


@installer_app.command("plan")
def installer_plan_command(
    dry_run: params.DryRun = False,
) -> None:
    """Show the AWS actions required to deploy initialized installer configuration."""
    run_cli_installer_plan(dry_run=dry_run)


@installer_app.command("deploy")
def installer_deploy_command(
    dry_run: params.DryRun = False,
    force: params.Force = False,
) -> None:
    """Deploy the LZA installer CloudFormation stack for the current workspace."""
    run_cli_installer_deploy(
        dry_run=dry_run,
        force=force,
    )


@installer_app.command("import")
def installer_import_command(
    installer_stack_name: params.InstallerStackName = None,
    dry_run: params.DryRun = False,
) -> None:
    """Import deployed CloudFormation installer parameters and template data."""
    run_cli_installer_import(
        installer_stack_name=installer_stack_name,
        dry_run=dry_run,
    )


@status_app.callback(invoke_without_command=True)
def status_root_callback(
    ctx: typer.Context,
) -> None:
    """Show overall workspace status overview."""
    if ctx.invoked_subcommand is None:
        run_cli_status_root()


@status_app.command("installer")
@installer_app.command("status")
def status_installer_command() -> None:
    """Show the current installer deployment state."""
    run_cli_status_installer()


@status_app.command("config")
@config_app.command("status")
def status_config_command() -> None:
    """Show configuration repository status details."""
    run_cli_status_config()


@pipeline_app.command("start")
def pipeline_start_command(
    pipeline_name: params.PipelineName = None,
    dry_run: params.DryRun = False,
    allow_concurrent: params.AllowConcurrent = False,
) -> None:
    """Start an LZA CodePipeline execution."""
    run_cli_pipeline_start(
        pipeline_name=pipeline_name,
        dry_run=dry_run,
        allow_concurrent=allow_concurrent,
    )


@pipeline_app.command("watch")
def pipeline_watch_command(
    pipeline_name: params.PipelineName = None,
    execution_id: params.ExecutionId = None,
    poll_interval: params.PollInterval = None,
    verbose: params.Verbose = False,
) -> None:
    """Monitor an existing LZA CodePipeline execution."""
    run_cli_pipeline_watch(
        pipeline_name=pipeline_name,
        execution_id=execution_id,
        poll_interval=poll_interval,
        verbose=verbose,
    )


app.add_typer(config_app, name="config")
app.add_typer(installer_app, name="installer")
app.add_typer(pipeline_app, name="pipeline")
app.add_typer(status_app, name="status")
worker_app = typer.Typer(help="Manage the local publication worker.", no_args_is_help=True)
app.add_typer(worker_app, name="worker")


@worker_app.command("register")
def worker_register(registry_url: str) -> None:
    """Enroll with a single-use token from the registry Workers page."""
    token = typer.prompt("Enrollment token", hide_input=True)
    identity = register(registry_url, token)
    typer.echo(f"Registered worker {identity}.")


@worker_app.command("bind")
def worker_bind(workspace_dir: Path = Path(".")) -> None:
    """Bind the customer from the workspace registry link."""
    customer_id = bind(workspace_dir)
    typer.echo(f"Bound {customer_id} for local status publication.")


@worker_app.command("run")
def worker_run() -> None:
    """Poll the registry until stopped, finishing any current publication."""
    run_worker()


registry_app = typer.Typer(help="Publish status to the customer registry.", no_args_is_help=True)
app.add_typer(registry_app, name="registry")


@registry_app.command("publish")
def registry_publish_command(dry_run: params.DryRun = False) -> None:
    """Publish a status snapshot for the current workspace."""
    try:
        snapshot_json = publish_workspace_snapshot(dry_run=dry_run)
    except RegistrySnapshotRejected as exc:
        raise RegistrySnapshotRejected(escape(str(exc))) from None
    typer.echo(
        snapshot_json if snapshot_json is not None else "Registry accepted the status snapshot."
    )


def _is_interactive() -> bool:
    return sys.stdin.isatty()


@app.callback()
def root(version: params.Version = False) -> None:
    """Run LZA Workbench."""


@app.command("init")
def init_command(
    customer_name: params.CustomerName,
    workspace_dir: params.WorkspaceDir = None,
    aws_auth_type: params.AwsAuthType = "profile",
    aws_profile: params.AwsProfile = "",
    aws_role_arn: params.AwsRoleArn = "",
    aws_region: params.AwsRegion = "",
    lza_version: params.LzaVersion = None,
    dry_run: params.DryRun = False,
    force: params.Force = False,
    skip_aws_check: params.SkipAwsCheck = False,
    connected: bool = typer.Option(
        False, help="Adopt an existing deployment and connect to the Registry."
    ),
    installer_stack_name: str | None = typer.Option(
        None, help="Live installer stack name for connected init."
    ),
    config_repository_url: str | None = typer.Option(
        None, help="Local Git URL for a connected external repository."
    ),
) -> None:
    """Create a workspace or adopt an existing deployment with --connected."""
    if connected:
        if force or dry_run or skip_aws_check or lza_version is not None:
            raise LzaError(
                "Connected init requires live discovery and a new directory. Omit --force, --dry-run, --skip-aws-check and --lza-version."
            )
        path, customer_id, missing = onboard_workspace(
            customer_name=customer_name,
            workspace_dir=workspace_dir,
            aws_auth_type=aws_auth_type,
            aws_profile=aws_profile or None,
            aws_role_arn=aws_role_arn or None,
            aws_region=aws_region,
            stack_name=installer_stack_name,
            repository_url=config_repository_url,
        )
        typer.echo(f"Connected workspace {path} to customer {customer_id}.")
        if missing:
            typer.echo("Installer parameters unavailable from AWS: " + ", ".join(missing))
        return
    if installer_stack_name or config_repository_url:
        raise LzaError("--installer-stack-name and --config-repository-url require --connected.")

    run_cli_workspace_init(
        customer_name=customer_name,
        workspace_dir=workspace_dir,
        aws_auth_type=aws_auth_type,
        aws_profile=aws_profile,
        aws_role_arn=aws_role_arn,
        aws_region=aws_region,
        lza_version=lza_version,
        dry_run=dry_run,
        force=force,
        skip_aws_check=skip_aws_check,
        interactive=_is_interactive(),
    )


@app.command("import")
def import_command(
    workspace_dir: params.ImportWorkspaceDir = Path("."),
    customer_name: params.ImportCustomerName = None,
    config_dir: params.LzaConfigDir = None,
    aws_auth_type: params.AwsAuthType = "profile",
    aws_profile: params.AwsProfile = "",
    aws_region: params.AwsRegion = "",
    lza_version: params.LzaVersion = None,
    installer_stack_name: params.InstallerStackName = None,
    dry_run: params.DryRun = False,
    force: params.Force = False,
    repair: params.Repair = False,
    skip_aws_check: params.SkipAwsCheck = False,
    prime_credentials: params.PrimeCredentials = False,
) -> None:
    """Adopt an existing customer-owned LZA configuration."""
    run_cli_workspace_import(
        customer_name=customer_name,
        workspace_dir=workspace_dir,
        config_dir=config_dir,
        aws_auth_type=aws_auth_type,
        aws_profile=aws_profile,
        aws_region=aws_region,
        lza_version=lza_version,
        installer_stack_name=installer_stack_name,
        dry_run=dry_run,
        force=force,
        repair=repair,
        skip_aws_check=skip_aws_check,
        prime_credentials=prime_credentials,
        interactive=_is_interactive(),
    )


@app.command("uninstall")
def uninstall_command(
    workspace_dir: params.WorkspaceDir = None,
    regions: params.UninstallRegions = None,
    all_regions: params.UninstallAllRegions = False,
    accounts: params.UninstallAccounts = None,
    assume_role_name: params.AssumeRoleName = "AWSAccelerator-PipelineRole",
    profiles_file: params.ProfilesFile = None,
    delete_s3_buckets: params.DeleteS3Buckets = False,
    delete_retained_resources: params.DeleteRetainedResources = False,
    skip_installer: params.SkipInstaller = False,
    skip_pipeline: params.SkipPipeline = False,
    allow_incomplete_discovery: params.AllowIncompleteDiscovery = False,
    plan_digest: params.PlanDigest = None,
    dry_run: params.DryRun = False,
    force: params.Force = False,
) -> None:
    """Uninstall the LZA solution across managed accounts and regions."""
    run_cli_uninstall(
        workspace_dir=workspace_dir,
        regions=regions,
        all_regions=all_regions,
        accounts=accounts,
        assume_role_name=assume_role_name,
        profiles_file=profiles_file,
        delete_s3_buckets=delete_s3_buckets,
        delete_retained_resources=delete_retained_resources,
        skip_installer=skip_installer,
        skip_pipeline=skip_pipeline,
        allow_incomplete_discovery=allow_incomplete_discovery,
        plan_digest=plan_digest,
        dry_run=dry_run,
        force=force,
        interactive=_is_interactive(),
    )


@app.command("ui")
def ui_command(
    workspace_dir: params.UiWorkspaceDir = None,
    host: params.UiHost = "127.0.0.1",
    port: params.UiPort = 8000,
    no_browser: params.NoBrowser = False,
    dev: params.UiDev = False,
) -> None:
    """Start the local LZA Workbench Web interface."""
    from lza_workbench.interfaces.web.main import run_web_server
    from lza_workbench.workspace.paths import resolve_workspace_dir

    target_dir = workspace_dir or Path.cwd()
    resolved_workspace: Path | None = None
    try:
        resolved_workspace = resolve_workspace_dir(target_dir)
    except LzaError:
        resolved_workspace = None

    run_web_server(
        workspace_dir=resolved_workspace,
        host=host,
        port=port,
        open_browser=not no_browser,
        dev=dev,
    )


@config_app.command("init")
def config_init_command(
    template: params.ConfigTemplate = None,
    force: params.Force = False,
    dry_run: params.DryRun = False,
) -> None:
    """Initialize local LZA configuration in the current workspace from a template."""
    run_cli_init_config(
        template=template,
        force=force,
        dry_run=dry_run,
    )


@config_app.command("download")
@config_app.command("pull")
def config_pull_command(
    dry_run: params.DryRun = False,
    force: params.Force = False,
    extract: params.Extract = True,
) -> None:
    """Synchronize remote LZA configuration to local workspace."""
    run_cli_pull_config(
        dry_run=dry_run,
        force=force,
        extract=extract,
        interactive=_is_interactive(),
    )


@config_app.command("upload")
@config_app.command("push")
def config_push_command(
    dry_run: params.DryRun = False,
    force: params.ConfigPushForce = False,
) -> None:
    """Synchronize local LZA configuration to configured remote repository."""
    run_cli_push_config(
        dry_run=dry_run,
        force=force,
        interactive=_is_interactive(),
    )


@config_app.command("deploy")
def config_deploy_command(
    dry_run: params.DryRun = False,
    no_watch: params.NoWatch = False,
    verbose: params.Verbose = False,
) -> None:
    """Synchronize configuration to remote destination and trigger LZA pipeline execution."""
    run_cli_deploy_config(
        dry_run=dry_run,
        no_watch=no_watch,
        verbose=verbose,
    )


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return a process-style exit code."""
    try:
        app(args=argv, standalone_mode=False)
    except typer.Exit as exc:
        return int(exc.exit_code or 0)
    except LzaError as exc:
        print_error(str(exc))
        return 1
    except Exception as exc:
        show = getattr(exc, "show", None)
        exit_code = getattr(exc, "exit_code", None)
        if callable(show) and isinstance(exit_code, int):
            show()
            if exc.__class__.__name__ == "NoArgsIsHelpError":
                return 0
            return exit_code
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
