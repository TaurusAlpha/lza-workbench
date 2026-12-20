"""Connect a new workspace to an existing LZA deployment via read-only discovery."""

import os
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import BadZipFile

import httpx2
from pydantic import ValidationError

from lza_workbench.configuration.pull import pull_configuration_workflow
from lza_workbench.configuration.validation import validate_yaml_syntax
from lza_workbench.errors import LzaError
from lza_workbench.infrastructure.aws.cloudformation import (
    get_cloudformation_stack_status,
)
from lza_workbench.infrastructure.aws.session import resolve_aws_execution_context
from lza_workbench.installer.sync import (
    apply_installer_config_sync,
    apply_installer_state_sync,
    sync_installer_template,
)
from lza_workbench.installer.templates import inspect_template_parameters
from lza_workbench.installer.versions.detection import read_deployed_installer
from lza_workbench.interfaces.worker.config import (
    WorkerConfig,
    bind,
    load_config,
    private_config_path,
)
from lza_workbench.workspace.initialize import create_workspace, init_workspace
from lza_workbench.workspace.paths import normalize_customer_slug
from lza_workbench.workspace.persistence import write_workspace_config
from lza_workbench.workspace.schema import RegistryLink


def registry_match(worker: WorkerConfig, target: dict[str, str], *, check_only: bool) -> str | None:
    if not worker.worker_id or not worker.credential:
        raise LzaError("Register this worker before running connected init.")
    url = f"{str(worker.registry_url).rstrip('/')}/api/v1/worker/onboard"
    try:
        with httpx2.Client(verify=True, follow_redirects=False, timeout=15,
            trust_env=worker.registry_url.scheme == "https",) as client:
            response = client.post(
                url,
                headers={"Authorization": f"Bearer {worker.credential.get_secret_value()}"},
                json={**target, "check_only": check_only},
            )
            if response.status_code in (401, 403, 409, 422):
                errors = {
                    401: "Worker credential rejected. Check registration.",
                    403: "Worker access to the customer was blocked by an administrator.",
                    409: "Live installer conflicts with the registered target or generation.",
                    422: "Registry rejected the AWS target assertion.",
                }
                raise LzaError(errors[response.status_code])
            response.raise_for_status()
            customer_id = response.json()["customer_id"]
    except (httpx2.HTTPError, ValueError, KeyError, TypeError):
        raise LzaError(
            "Could not match the AWS customer in the Registry. Retry when it is available."
        ) from None
    if customer_id is None and check_only:
        return None
    if not isinstance(customer_id, str) or not re.fullmatch(r"[a-z0-9-]{1,63}", customer_id):
        raise LzaError("Registry returned an invalid customer identity.")
    return customer_id


def ensure_unbound(worker: WorkerConfig, customer_id: str | None) -> None:
    if customer_id is not None and customer_id in worker.customers:
        raise LzaError("Customer already has a local binding on this worker.")


def external_repository_url(url: str | None, owner: str | None, name: str | None) -> str:
    """Match an engineer-supplied Git clone URL to the discovered repository."""
    if not url:
        raise LzaError("Supply --config-repository-url for the discovered external Git repository.")
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise LzaError("Enter a valid Git clone URL.") from None
    if (
        parsed.scheme not in {"https", "ssh"}
        or not parsed.hostname
        or parsed.password is not None
        or (parsed.scheme == "https" and parsed.username is not None)
        or parsed.query
        or parsed.fragment
        or not owner
        or not name
        or parsed.path.rstrip("/").removesuffix(".git").strip("/") != f"{owner}/{name}"
    ):
        raise LzaError(
            "Use a credential-free HTTPS or SSH clone URL matching the deployed owner and repository."
        )
    return url


def onboard_workspace(
    *,
    customer_name: str,
    workspace_dir: Path | None,
    aws_auth_type: str,
    aws_profile: str | None,
    aws_role_arn: str | None,
    aws_region: str,
    stack_name: str | None,
    repository_url: str | None,
) -> tuple[Path, str, list[str]]:
    if not aws_region.strip():
        raise LzaError("Connected init requires --aws-region set to the LZA home region.")
    worker = load_config()
    if not worker.credential or not worker.worker_id:
        raise LzaError("Register this worker before running connected init.")
    folder = (worker.workspace_root or Path.cwd()).expanduser().resolve()
    requested = workspace_dir or folder / normalize_customer_slug(customer_name)
    if requested.expanduser().is_symlink():
        raise LzaError("Connected init requires a new workspace directory.")
    target_dir = requested.expanduser().resolve()
    if target_dir.exists() or private_config_path().parent.resolve().is_relative_to(target_dir):
        raise LzaError("Connected init requires a new directory outside the worker configuration.")
    if not target_dir.parent.is_dir():
        raise LzaError("Create the workspace parent directory before running connected init.")

    initial = init_workspace(
        customer_name=customer_name,
        workspace_dir=target_dir,
        aws_auth_type=aws_auth_type,
        aws_profile=aws_profile,
        aws_role_arn=aws_role_arn,
        aws_region=aws_region,
        dry_run=True,
    )
    config, state = initial.config, initial.state
    aws = config.aws
    context = resolve_aws_execution_context(
        profile=aws.profile,
        region=aws.region,
        role_arn=aws.role_arn,
        require_identity=True,
    )
    account = context.require_live().get("account", "")
    if not re.fullmatch(r"[0-9]{12}", account):
        raise LzaError("STS did not return a valid AWS account ID.")
    aws.account_id = account
    aws.region = context.region
    name = (stack_name or config.environment_target.installer_stack_name).strip()
    cfn = context.factory.get_client("cloudformation")
    started = datetime.now(UTC)
    stack = get_cloudformation_stack_status(client=cfn, stack_name=name)
    arn = (stack.stack_id or "").split(":")
    if (
        not stack.exists
        or stack.stack_status
        not in {"CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE", "IMPORT_COMPLETE"}
        or len(arn) != 6
        or arn[0] != "arn"
        or not arn[1].startswith("aws")
        or arn[2:5] != ["cloudformation", aws.region, account]
        or not re.fullmatch(rf"stack/{re.escape(name)}/[^/]+", arn[5])
        or stack.deployed_parameters.get("ConfigurationRepositoryLocation")
        not in {"s3", "codecommit", "codeconnection"}
    ):
        raise LzaError(
            "Could not verify a deployed LZA installer and its configuration source. Check account, home region, stack name and DescribeStacks access."
        )
    assert stack.stack_id is not None
    assertion = {
        "management_account_id": account,
        "home_region": aws.region,
        "installer_stack_name": name,
        "installer_stack_id": stack.stack_id,
        "collection_started_at": started.isoformat(),
    }
    existing_id = registry_match(worker, assertion, check_only=True)
    ensure_unbound(worker, existing_id)

    template, version = read_deployed_installer(
        cfn_client=cfn,
        ssm_client=context.factory.get_client("ssm"),
        stack_id=stack.stack_id,
        stack_name=name,
        accelerator_prefix=stack.deployed_parameters.get("AcceleratorPrefix")
        or config.lza.accelerator_prefix,
    )
    if not template:
        raise LzaError(
            "Cannot read the live installer template. Check cloudformation:GetTemplate access."
        )
    if version is None:
        raise LzaError(
            "The deployed LZA version could not be recovered from SSM or the live template."
        )
    config.installer.stack_name = name

    with TemporaryDirectory(prefix=".lza-onboard-", dir=target_dir.parent) as temporary:
        stage = Path(temporary) / "workspace"
        template_path = sync_installer_template(
            workspace_dir=stage,
            config=config,
            state=state,
            template_body=template,
        )
        definitions = inspect_template_parameters(template_path)
        missing = sorted(
            key
            for key in definitions
            if (
                key not in stack.deployed_parameters
                or definitions[key].get("NoEcho") in (True, "true", "True")
                or re.fullmatch(r"\*+", stack.deployed_parameters[key])
            )
        )
        recovered_stack = replace(
            stack,
            deployed_parameters={
                key: value for key, value in stack.deployed_parameters.items() if key not in missing
            },
        )
        parameters = recovered_stack.deployed_parameters
        required = {"ConfigurationRepositoryLocation"}
        source = stack.deployed_parameters["ConfigurationRepositoryLocation"]
        if source == "codeconnection" or (
            source == "codecommit"
            and stack.deployed_parameters.get("UseExistingConfigRepo") == "Yes"
        ):
            required.update({"ExistingConfigRepositoryName", "ExistingConfigRepositoryBranchName"})
        if source == "codeconnection":
            required.update({"ExistingConfigRepositoryOwner", "ConfigCodeConnectionArn"})
        missing_source = sorted(key for key in required if not parameters.get(key))
        if missing_source:
            raise LzaError(
                "Could not recover configuration source parameters: " + ", ".join(missing_source)
            )
        apply_installer_config_sync(
            config=config, cfn_status=recovered_stack, deployed_version=version
        )
        apply_installer_state_sync(
            state=state,
            cfn_status=recovered_stack,
            deployed_version=version,
            account_id=account,
        )
        state.workspace.imported = True
        state.workspace.imported_at = datetime.now(UTC)
        repo = config.configuration.repository
        if repo.type == "codeconnection":
            repo.repository = external_repository_url(
                repository_url, repo.owner, repo.repository_name
            )
        elif repository_url:
            raise LzaError("--config-repository-url is for a deployed CodeConnection repository.")
        if repo.type == "codecommit" and aws.role_arn:
            raise LzaError(
                "For CodeCommit, put role assumption in the AWS profile so STS and Git use the same account."
            )
        try:
            create_workspace(workspace_dir=stage, config=config, state=state)
            pull = pull_configuration_workflow(target_dir=stage)
            if any(item.is_symlink() for item in pull.config_dir.rglob("*")):
                raise LzaError("Configuration repository contains symbolic links.")
            if not pull.files_count or not validate_yaml_syntax(pull.config_dir):
                raise LzaError("No usable configuration files were downloaded.")
        except (LzaError, OSError, ValidationError, BadZipFile) as exc:
            raise LzaError(
                "Could not download and validate the live configuration. Check repository access, settings and contents."
            ) from exc

        latest = get_cloudformation_stack_status(client=cfn, stack_name=name)
        if (latest.stack_id, latest.stack_status, latest.deployed_parameters) != (
            stack.stack_id,
            stack.stack_status,
            stack.deployed_parameters,
        ):
            raise LzaError("The installer changed during onboarding. Retry after it settles.")

        # Reserve the destination without replacing any pre-existing workspace.
        try:
            target_dir.mkdir(mode=0o700)
        except OSError:
            raise LzaError(
                "Could not reserve the workspace directory. Check for a collision or permissions."
            ) from None
        installed = False
        try:
            customer_id = registry_match(worker, assertion, check_only=False)
            assert customer_id is not None
            ensure_unbound(load_config(), customer_id)
            config.registry = RegistryLink(url=str(worker.registry_url), customer_id=customer_id)
            write_workspace_config(stage, config)
            os.rename(stage, target_dir)
            installed = True
        finally:
            if not installed:
                try:
                    target_dir.rmdir()
                except OSError:
                    # Preserve any files written by another process after the reservation.
                    pass
    try:
        bind(target_dir)
    except LzaError:
        raise LzaError(
            f"Workspace created at {target_dir}. Run lza worker bind --workspace-dir with that path to complete binding."
        ) from None
    return target_dir, customer_id, missing
