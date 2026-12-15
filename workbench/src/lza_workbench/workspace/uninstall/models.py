"""Data models for LZA solution uninstallation."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from lza_workbench.errors import LzaError

if TYPE_CHECKING:
    from lza_workbench.workspace.context import WorkspaceContext


@dataclass(frozen=True)
class UninstallTarget:
    """Customer and environment target metadata for LZA uninstallation."""

    customer_name: str
    customer_slug: str
    accelerator_prefix: str = "AWSAccelerator"
    management_account_id: str | None = None
    home_region: str = "us-east-1"
    management_profile: str | None = None
    workspace_dir: Path | None = None
    config_dir: Path | None = None
    record_dir: Path | None = None

    @property
    def state_dir(self) -> Path | None:
        if self.record_dir is not None:
            return self.record_dir
        return (self.workspace_dir / ".lza") if self.workspace_dir is not None else None

    def require_record_dir(self) -> Path:
        if self.state_dir is None:
            raise LzaError(
                "Uninstall execution requires a durable record directory (record_dir or workspace_dir)."
            )
        return self.state_dir

    @classmethod
    def from_workspace(cls, context: WorkspaceContext) -> UninstallTarget:
        return cls(
            customer_name=context.config.customer.name,
            customer_slug=context.config.customer.slug,
            accelerator_prefix=context.config.lza.accelerator_prefix or "AWSAccelerator",
            management_account_id=(
                context.config.aws.account_id
                or (context.state.observed_account_id if context.state else None)
            ),
            home_region=context.config.aws.region or "us-east-1",
            management_profile=context.config.aws.profile,
            workspace_dir=context.workspace_dir,
            config_dir=context.config_dir,
        )


@dataclass(frozen=True)
class UninstallOptions:
    """User-specified options for the uninstall workflow."""

    dry_run: bool = False
    force: bool = False
    regions: list[str] = field(default_factory=list)
    all_regions: bool = False
    accounts: list[str] = field(default_factory=list)
    assume_role_name: str = "AWSAccelerator-PipelineRole"
    profiles_file: str | None = None
    delete_s3_buckets: bool = False
    delete_retained_resources: bool = False
    skip_installer: bool = False
    skip_pipeline: bool = False
    allow_incomplete_discovery: bool = False
    max_workers: int = 10


@dataclass(frozen=True)
class UninstallDiscoveryFinding:
    """Structured discovery failure or skipped scope recorded during uninstall planning."""

    scope: str
    category: str
    message: str
    account_id: str | None = None
    region: str | None = None
    resource: str | None = None


@dataclass(frozen=True)
class UninstallAccountTarget:
    """Target AWS account for uninstallation inspection and cleanup."""

    account_id: str
    name: str
    is_management: bool = False
    profile: str | None = None
    role_name: str | None = None


@dataclass
class UninstallStack:
    """CloudFormation stack identified for deletion."""

    stack_name: str
    account_id: str
    account_name: str
    region: str
    stack_id: str | None = None
    creation_time: datetime | None = None
    termination_protection: bool = False
    is_pipeline_or_installer: bool = False
    retained_resources: list[UninstallRetainedResource] = field(default_factory=list)


@dataclass
class UninstallRetainedResource:
    """Physical resource with DeletionPolicy: Retain."""

    account_id: str
    region: str
    stack_name: str
    logical_id: str
    physical_id: str
    resource_type: str
    action_status: str = "RETAINED"
    actually_deleted: bool = False


@dataclass
class UninstallS3Bucket:
    """LZA-managed S3 bucket identified for cleanup."""

    bucket_name: str
    account_id: str
    region: str
    action_status: str = "RETAINED"
    actually_deleted: bool = False


@dataclass
class UninstallPlan:
    """Consolidated inventory and ordered execution plan for uninstall."""

    customer_name: str
    customer_slug: str
    accelerator_prefix: str
    accounts: list[UninstallAccountTarget]
    regions: list[str]
    stacks: list[UninstallStack]
    retained_resources: list[UninstallRetainedResource]
    s3_buckets: list[UninstallS3Bucket]
    discovery_findings: list[UninstallDiscoveryFinding] = field(default_factory=list)

    @property
    def has_discovery_findings(self) -> bool:
        return bool(self.discovery_findings)

    @property
    def total_stacks(self) -> int:
        return len(self.stacks)

    @property
    def protected_stacks(self) -> int:
        return sum(1 for s in self.stacks if s.termination_protection)

    @property
    def total_retained_resources(self) -> int:
        return len(self.retained_resources)

    @property
    def total_s3_buckets(self) -> int:
        return len(self.s3_buckets)


@dataclass
class UninstallProgress:
    """Execution progress tracker and audit record."""

    customer_slug: str
    started_at: str
    completed_at: str | None = None
    status: str = "NOT_STARTED"  # NOT_STARTED, IN_PROGRESS, COMPLETED, FAILED, INTERRUPTED
    deleted_stacks: list[str] = field(default_factory=list)
    deleted_stack_keys: list[str] = field(default_factory=list)
    failed_stacks: list[dict[str, str]] = field(default_factory=list)
    deleted_retained: list[dict[str, str]] = field(default_factory=list)
    failed_retained: list[dict[str, str]] = field(default_factory=list)
    deleted_buckets: list[str] = field(default_factory=list)
    failed_buckets: list[dict[str, str]] = field(default_factory=list)
    retained_resources_remaining: list[dict[str, str]] = field(default_factory=list)
    incomplete_discovery_override: bool = False
    discovery_findings: list[dict[str, str | None]] = field(default_factory=list)
    plan_digest: str | None = None
    error: str | None = None


def stack_resume_key(account_id: str, region: str, stack_name: str) -> str:
    """Return the unique composite resume key for a stack across accounts and regions."""
    return f"{account_id}:{region}:{stack_name}"


def _canonical_plan_sets(
    plan: UninstallPlan,
    options: UninstallOptions,
    *,
    selected_bucket_names: Iterable[str] | None = None,
    selected_retained_ids: Iterable[str] | None = None,
) -> dict[str, object]:
    selected_buckets_set = set(selected_bucket_names) if selected_bucket_names is not None else None
    selected_retained_set = set(selected_retained_ids) if selected_retained_ids is not None else None

    if not options.delete_s3_buckets:
        buckets: list[str] = []
    else:
        buckets = sorted(
            {
                f"{b.account_id}/{b.region}/{b.bucket_name}"
                for b in plan.s3_buckets
                if selected_buckets_set is None or b.bucket_name in selected_buckets_set
            }
        )

    if not options.delete_retained_resources:
        retained: list[str] = []
    else:
        retained = sorted(
            {
                f"{r.account_id}/{r.region}/{r.resource_type}/{r.physical_id}"
                for r in plan.retained_resources
                if selected_retained_set is None or r.physical_id in selected_retained_set
            }
        )

    return {
        "accounts": sorted({a.account_id for a in plan.accounts}),
        "buckets": buckets,
        "options": {
            "accelerator_prefix": plan.accelerator_prefix,
            "delete_retained_resources": bool(options.delete_retained_resources),
            "delete_s3_buckets": bool(options.delete_s3_buckets),
            "skip_installer": bool(options.skip_installer),
            "skip_pipeline": bool(options.skip_pipeline),
        },
        "regions": sorted(set(plan.regions)),
        "retained_resources": retained,
        "stacks": sorted(
            {f"{s.account_id}/{s.region}/{s.stack_name}/{s.stack_id or ''}" for s in plan.stacks}
        ),
    }


def compute_uninstall_plan_digest(
    plan: UninstallPlan,
    options: UninstallOptions,
    *,
    selected_bucket_names: Iterable[str] | None = None,
    selected_retained_ids: Iterable[str] | None = None,
) -> str:
    """Compute a deterministic SHA-256 digest over the exact uninstall deletion set."""
    canonical = _canonical_plan_sets(
        plan,
        options,
        selected_bucket_names=selected_bucket_names,
        selected_retained_ids=selected_retained_ids,
    )
    encoded = json.dumps(canonical, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def canonical_plan_sets(
    plan: UninstallPlan,
    options: UninstallOptions,
    *,
    selected_bucket_names: Iterable[str] | None = None,
    selected_retained_ids: Iterable[str] | None = None,
) -> dict[str, object]:
    """Return the canonicalized deletion-set representation used for plan digests."""
    return _canonical_plan_sets(
        plan,
        options,
        selected_bucket_names=selected_bucket_names,
        selected_retained_ids=selected_retained_ids,
    )


def diff_canonical_plan_sets(
    prev: dict[str, object],
    curr: dict[str, object],
) -> dict[str, list[str]]:
    """Return added and removed deletion-set items between two canonical plan sets."""
    added: list[str] = []
    removed: list[str] = []
    for key, label in (
        ("accounts", "account"),
        ("regions", "region"),
        ("stacks", "stack"),
        ("buckets", "bucket"),
        ("retained_resources", "retained"),
    ):
        prev_items = set(prev[key])  # type: ignore[arg-type]
        curr_items = set(curr[key])  # type: ignore[arg-type]
        for item in sorted(curr_items - prev_items):
            added.append(f"{label}:{item}")
        for item in sorted(prev_items - curr_items):
            removed.append(f"{label}:{item}")

    prev_opts = prev["options"]  # type: ignore[assignment]
    curr_opts = curr["options"]  # type: ignore[assignment]
    for opt_key in sorted(prev_opts):  # type: ignore[arg-type]
        if prev_opts[opt_key] != curr_opts[opt_key]:  # type: ignore[index]
            removed.append(f"option:{opt_key}={prev_opts[opt_key]}")  # type: ignore[index]
            added.append(f"option:{opt_key}={curr_opts[opt_key]}")  # type: ignore[index]

    return {"added": added, "removed": removed}


def diff_uninstall_plans(
    reviewed_plan: UninstallPlan,
    current_plan: UninstallPlan,
    reviewed_options: UninstallOptions,
    current_options: UninstallOptions,
    *,
    reviewed_bucket_names: Iterable[str] | None = None,
    current_bucket_names: Iterable[str] | None = None,
    reviewed_retained_ids: Iterable[str] | None = None,
    current_retained_ids: Iterable[str] | None = None,
) -> dict[str, list[str]]:
    """Return added and removed deletion-set items between reviewed and current plans."""
    prev = _canonical_plan_sets(
        reviewed_plan,
        reviewed_options,
        selected_bucket_names=reviewed_bucket_names,
        selected_retained_ids=reviewed_retained_ids,
    )
    curr = _canonical_plan_sets(
        current_plan,
        current_options,
        selected_bucket_names=current_bucket_names,
        selected_retained_ids=current_retained_ids,
    )
    return diff_canonical_plan_sets(prev, curr)
