"""Inventory discovery engine for LZA solution uninstallation."""

from __future__ import annotations

import concurrent.futures
import json
from pathlib import Path
from typing import TYPE_CHECKING

from botocore.exceptions import ClientError
from ruamel.yaml import YAML

from lza_workbench.configuration.validation import parse_yaml_file
from lza_workbench.errors import LzaError
from lza_workbench.infrastructure.aws.cloudformation import (
    get_stack_resources,
    list_matching_stacks,
)
from lza_workbench.infrastructure.aws.errors import AwsErrorCategory, classify_aws_error
from lza_workbench.infrastructure.aws.organizations import list_organization_accounts
from lza_workbench.infrastructure.aws.s3 import list_buckets_by_prefix
from lza_workbench.infrastructure.aws.session import (
    AwsExecutionContext,
    resolve_aws_execution_context,
)
from lza_workbench.workspace.target_verification import verify_management_account
from lza_workbench.workspace.uninstall.models import (
    UninstallAccountTarget,
    UninstallDiscoveryFinding,
    UninstallOptions,
    UninstallPlan,
    UninstallRetainedResource,
    UninstallS3Bucket,
    UninstallStack,
    UninstallTarget,
)

_THROTTLING_CODES = frozenset(
    {
        "Throttling",
        "ThrottlingException",
        "RequestLimitExceeded",
        "TooManyRequestsException",
        "SlowDown",
    }
)


def _classify_discovery_error(exc: Exception) -> str:
    target_exc = exc.__cause__ if isinstance(exc.__cause__, Exception) else exc
    if isinstance(target_exc, ClientError):
        code = target_exc.response.get("Error", {}).get("Code", "")
        if code in _THROTTLING_CODES:
            return "throttling"
    info = classify_aws_error(target_exc)
    if info.code in _THROTTLING_CODES:
        return "throttling"
    if info.category == AwsErrorCategory.ACCESS_DENIED:
        return "access_denied"
    if info.category == AwsErrorCategory.UNAVAILABLE:
        return "auth_unavailable"
    return "unexpected_error"

if TYPE_CHECKING:
    from lza_workbench.workspace.schema import AwsConfig


def resolve_uninstall_execution_context(aws_config: AwsConfig) -> AwsExecutionContext:
    execution_context = resolve_aws_execution_context(
        profile=aws_config.profile,
        region=aws_config.region,
        role_arn=aws_config.role_arn,
        prime_credentials=aws_config.prime_credentials,
    )
    verify_management_account(
        expected_account_id=aws_config.account_id,
        aws_context=execution_context,
    )
    return execution_context


def _read_regions_from_global_config(
    config_dir: Path,
    *,
    findings: list[UninstallDiscoveryFinding] | None = None,
) -> list[str]:
    global_config_path = config_dir / "global-config.yaml"
    if not global_config_path.is_file():
        alt_path = config_dir / "global-config.yml"
        if alt_path.is_file():
            global_config_path = alt_path

    if not global_config_path.is_file():
        return []

    try:
        data = parse_yaml_file(global_config_path)
        if isinstance(data, dict):
            regions: set[str] = set()
            home_region = data.get("homeRegion")
            if home_region and isinstance(home_region, str):
                regions.add(home_region.strip())
            enabled = data.get("enabledRegions", [])
            if isinstance(enabled, list):
                for r in enabled:
                    if isinstance(r, str):
                        regions.add(r.strip())
            if regions:
                return sorted(regions)
    except Exception as exc:
        if findings is not None:
            findings.append(
                UninstallDiscoveryFinding(
                    scope="global_config",
                    category=_classify_discovery_error(exc),
                    message=f"Failed to read regions from '{global_config_path}': {exc}",
                    resource=str(global_config_path),
                )
            )
    return []


def resolve_target_regions(
    target: UninstallTarget,
    execution_context: AwsExecutionContext,
    options: UninstallOptions,
    *,
    findings: list[UninstallDiscoveryFinding] | None = None,
) -> list[str]:
    """Resolve target regions from options, global-config.yaml, or AWS."""
    if options.regions:
        return sorted({r.strip() for r in options.regions if r.strip()})

    if options.all_regions:
        try:
            ec2 = execution_context.factory.get_client("ec2")
            resp = ec2.describe_regions(AllRegions=False)
            return sorted(r["RegionName"] for r in resp.get("Regions", []))
        except Exception as exc:
            raise LzaError(f"Failed to query AWS regions: {exc}") from exc

    # Default to global-config.yaml when a local configuration directory is provided
    if target.config_dir is not None:
        regions = _read_regions_from_global_config(target.config_dir, findings=findings)
        if regions:
            return regions

    # Fallback to target home region
    fallback = target.home_region or "us-east-1"
    return [fallback]


def _load_accounts_from_profiles_file(
    profiles_file: str,
    mgmt_account_id: str,
    assume_role_name: str,
) -> list[UninstallAccountTarget]:
    path = Path(profiles_file)
    if not path.is_file():
        raise LzaError(f"Profiles file not found: {profiles_file}")

    try:
        content = path.read_text(encoding="utf-8")
        if path.suffix in (".yaml", ".yml"):
            yaml = YAML(typ="safe")
            data = yaml.load(content)
        else:
            data = json.loads(content)

        if not isinstance(data, list):
            raise LzaError("Profiles file must contain a list of account/profile mappings")

        targets: list[UninstallAccountTarget] = []
        for item in data:
            if isinstance(item, dict):
                acc_id = str(item.get("account_id") or item.get("account") or "").strip()
                prof = str(item.get("profile") or "").strip() or None
                name = str(item.get("name") or acc_id or "Account")
                if acc_id:
                    targets.append(
                        UninstallAccountTarget(
                            account_id=acc_id,
                            name=name,
                            is_management=(acc_id == mgmt_account_id),
                            profile=prof,
                            role_name=assume_role_name,
                        )
                    )
        return targets
    except Exception as exc:
        raise LzaError(f"Failed to read profiles file '{profiles_file}': {exc}") from exc


def _discover_organization_accounts(
    execution_context: AwsExecutionContext,
    mgmt_account_id: str,
    account_filter: list[str],
    assume_role_name: str,
    *,
    findings: list[UninstallDiscoveryFinding] | None = None,
) -> list[UninstallAccountTarget]:
    try:
        org_client = execution_context.factory.get_client("organizations")
        org_accounts = list_organization_accounts(client=org_client)
        if not org_accounts:
            return []

        filter_set = set(account_filter) if account_filter else None
        targets: list[UninstallAccountTarget] = []
        for acc in org_accounts:
            acc_id = acc["Id"]
            name = acc["Name"]
            if filter_set and acc_id not in filter_set and name not in filter_set:
                continue
            targets.append(
                UninstallAccountTarget(
                    account_id=acc_id,
                    name=name,
                    is_management=(acc_id == mgmt_account_id),
                    role_name=assume_role_name,
                )
            )
        return targets
    except Exception as exc:
        if findings is not None:
            findings.append(
                UninstallDiscoveryFinding(
                    scope="organizations",
                    category=_classify_discovery_error(exc),
                    message=str(exc),
                    account_id=mgmt_account_id or None,
                )
            )
        return []


def resolve_target_accounts(
    target: UninstallTarget,
    execution_context: AwsExecutionContext,
    options: UninstallOptions,
    *,
    findings: list[UninstallDiscoveryFinding] | None = None,
) -> list[UninstallAccountTarget]:
    """Resolve target accounts via profiles file, AWS Organizations, or target default."""
    mgmt_account_id = (
        target.management_account_id
        or execution_context.account_id
        or ""
    )

    # 1. Custom profiles file
    if options.profiles_file:
        targets = _load_accounts_from_profiles_file(
            options.profiles_file, mgmt_account_id, options.assume_role_name
        )
        if targets:
            return targets

    # 2. AWS Organizations discovery
    org_targets = _discover_organization_accounts(
        execution_context,
        mgmt_account_id,
        options.accounts,
        options.assume_role_name,
        findings=findings,
    )
    if org_targets:
        return org_targets

    # 3. Fallback to current management account
    if mgmt_account_id:
        return [
            UninstallAccountTarget(
                account_id=mgmt_account_id,
                name=target.customer_name or "Management",
                is_management=True,
                profile=target.management_profile,
            )
        ]

    raise LzaError("Could not resolve any target AWS accounts for uninstall.")



def _inspect_account_region(
    account: UninstallAccountTarget,
    region: str,
    execution_context: AwsExecutionContext,
    accelerator_prefix: str,
    options: UninstallOptions,
) -> tuple[
    list[UninstallStack],
    list[UninstallRetainedResource],
    list[UninstallS3Bucket],
    list[UninstallDiscoveryFinding],
]:
    """Inspect stacks, retained resources, and S3 buckets for one (account, region) pair."""
    # Build client factory for target account & region
    if account.profile:
        factory = execution_context.factory.for_profile(account.profile, region=region)
    elif account.is_management:
        factory = execution_context.factory.for_region(region)
    else:
        role_name = account.role_name or options.assume_role_name
        factory = execution_context.factory.for_account(account.account_id, role_name=role_name, region=region)

    discovered_stacks: list[UninstallStack] = []
    discovered_retained: list[UninstallRetainedResource] = []
    discovered_buckets: list[UninstallS3Bucket] = []
    region_findings: list[UninstallDiscoveryFinding] = []

    # 1. CloudFormation stacks
    try:
        cfn_client = factory.get_client("cloudformation")
        raw_stacks = list_matching_stacks(
            client=cfn_client,
            prefix=accelerator_prefix,
            account_id=account.account_id,
            region=region,
        )

        for s in raw_stacks:
            stack_name = s.get("StackName", "")
            is_pipeline_or_installer = stack_name in (
                "AWSAccelerator-PipelineStack",
                "AWSAccelerator-InstallerStack",
            ) or stack_name.endswith(("-InstallerStack", "-PipelineStack"))

            if is_pipeline_or_installer:
                if options.skip_pipeline and "Pipeline" in stack_name:
                    continue
                if options.skip_installer and "Installer" in stack_name:
                    continue

            term_protection = bool(s.get("EnableTerminationProtection", False))
            creation_time = s.get("CreationTime")

            # Retained resources
            retained_list: list[UninstallRetainedResource] = []
            try:
                resources = get_stack_resources(
                    client=cfn_client, stack_name=stack_name, raise_on_error=True
                )
                for res in resources:
                    if res.get("IsRetained"):
                        retained_item = UninstallRetainedResource(
                            account_id=account.account_id,
                            region=region,
                            stack_name=stack_name,
                            logical_id=str(res.get("LogicalResourceId", "")),
                            physical_id=str(res.get("PhysicalResourceId", "")),
                            resource_type=str(res.get("ResourceType", "")),
                            action_status="RETAINED",
                        )
                        retained_list.append(retained_item)
                        discovered_retained.append(retained_item)
            except Exception as exc:
                region_findings.append(
                    UninstallDiscoveryFinding(
                        scope="stack_resources",
                        category=_classify_discovery_error(exc),
                        message=str(exc),
                        account_id=account.account_id,
                        region=region,
                        resource=stack_name,
                    )
                )

            discovered_stacks.append(
                UninstallStack(
                    stack_name=stack_name,
                    stack_id=s.get("StackId"),
                    account_id=account.account_id,
                    account_name=account.name,
                    region=region,
                    creation_time=creation_time,
                    termination_protection=term_protection,
                    is_pipeline_or_installer=is_pipeline_or_installer,
                    retained_resources=retained_list,
                )
            )
    except Exception as exc:
        region_findings.append(
            UninstallDiscoveryFinding(
                scope="cloudformation",
                category=_classify_discovery_error(exc),
                message=str(exc),
                account_id=account.account_id,
                region=region,
            )
        )

    # 2. S3 buckets
    try:
        s3_client = factory.get_client("s3")
        prefixes_to_check = {accelerator_prefix.lower().rstrip("-"), "aws-accelerator"}
        found_bucket_names: set[str] = set()
        for pfx in prefixes_to_check:
            names = list_buckets_by_prefix(
                client=s3_client,
                prefix=pfx,
                account_id=account.account_id,
                region=region,
            )
            found_bucket_names.update(names)

        for b_name in sorted(found_bucket_names):
            discovered_buckets.append(
                UninstallS3Bucket(
                    bucket_name=b_name,
                    account_id=account.account_id,
                    region=region,
                    action_status="RETAINED",
                )
            )
    except Exception as exc:
        region_findings.append(
            UninstallDiscoveryFinding(
                scope="s3",
                category=_classify_discovery_error(exc),
                message=str(exc),
                account_id=account.account_id,
                region=region,
            )
        )

    return discovered_stacks, discovered_retained, discovered_buckets, region_findings


def sort_stacks_in_reverse_deployment_order(
    stacks: list[UninstallStack],
    mgmt_account_id: str,
) -> list[UninstallStack]:
    """Sort stacks in dependency-safe reverse deployment order.

    Order:
      1. Member account stacks: newest first (CreationTime descending).
      2. Management account workload and stage stacks: newest first.
      3. AWSAccelerator-PipelineStack.
      4. AWSAccelerator-InstallerStack.
    """
    member_stacks: list[UninstallStack] = []
    mgmt_stage_stacks: list[UninstallStack] = []
    pipeline_stacks: list[UninstallStack] = []
    installer_stacks: list[UninstallStack] = []

    for s in stacks:
        if "Pipeline" in s.stack_name:
            pipeline_stacks.append(s)
        elif "Installer" in s.stack_name:
            installer_stacks.append(s)
        elif s.account_id != mgmt_account_id:
            member_stacks.append(s)
        else:
            mgmt_stage_stacks.append(s)

    # Sort each group by creation_time descending (newest first)
    member_stacks.sort(
        key=lambda x: x.creation_time.timestamp() if x.creation_time else 0,
        reverse=True,
    )
    mgmt_stage_stacks.sort(
        key=lambda x: x.creation_time.timestamp() if x.creation_time else 0,
        reverse=True,
    )

    return member_stacks + mgmt_stage_stacks + pipeline_stacks + installer_stacks


def build_uninstall_plan(
    *,
    target: UninstallTarget,
    execution_context: AwsExecutionContext,
    options: UninstallOptions,
) -> UninstallPlan:
    """Discover all LZA resources and assemble an ordered UninstallPlan."""
    accelerator_prefix = target.accelerator_prefix or "AWSAccelerator"
    all_findings: list[UninstallDiscoveryFinding] = []
    regions = resolve_target_regions(target, execution_context, options, findings=all_findings)
    accounts = resolve_target_accounts(target, execution_context, options, findings=all_findings)

    all_stacks: list[UninstallStack] = []
    all_retained: list[UninstallRetainedResource] = []
    all_buckets: list[UninstallS3Bucket] = []

    tasks = [(acc, reg) for acc in accounts for reg in regions]

    with concurrent.futures.ThreadPoolExecutor(max_workers=options.max_workers) as executor:
        future_to_task = {
            executor.submit(
                _inspect_account_region,
                acc,
                reg,
                execution_context,
                accelerator_prefix,
                options,
            ): (acc, reg)
            for acc, reg in tasks
        }

        for future in concurrent.futures.as_completed(future_to_task):
            acc, reg = future_to_task[future]
            try:
                stacks, retained, buckets, region_findings = future.result()
                all_stacks.extend(stacks)
                all_retained.extend(retained)
                all_buckets.extend(buckets)
                all_findings.extend(region_findings)
            except Exception as exc:
                all_findings.append(
                    UninstallDiscoveryFinding(
                        scope="account_region",
                        category=_classify_discovery_error(exc),
                        message=str(exc),
                        account_id=acc.account_id,
                        region=reg,
                    )
                )

    all_findings.sort(
        key=lambda f: (
            f.scope,
            f.account_id or "",
            f.region or "",
            f.resource or "",
            f.category,
            f.message,
        )
    )

    mgmt_account_id = (
        target.management_account_id
        or execution_context.account_id
        or ""
    )
    ordered_stacks = sort_stacks_in_reverse_deployment_order(all_stacks, mgmt_account_id)

    return UninstallPlan(
        customer_name=target.customer_name,
        customer_slug=target.customer_slug,
        accelerator_prefix=accelerator_prefix,
        accounts=accounts,
        regions=regions,
        stacks=ordered_stacks,
        retained_resources=all_retained,
        s3_buckets=all_buckets,
        discovery_findings=all_findings,
    )


__all__ = [
    "build_uninstall_plan",
    "resolve_target_accounts",
    "resolve_target_regions",
    "resolve_uninstall_execution_context",
    "sort_stacks_in_reverse_deployment_order",
]
