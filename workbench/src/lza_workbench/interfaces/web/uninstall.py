"""Web API router for LZA uninstallation operations."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from lza_workbench.errors import LzaError
from lza_workbench.interfaces.web.context import ActiveWorkspaceContext
from lza_workbench.workspace.context import WorkspaceCapability, load_workspace_context
from lza_workbench.workspace.uninstall.executor import (
    execute_uninstall,
    load_or_init_progress,
)
from lza_workbench.workspace.uninstall.inventory import (
    build_uninstall_plan,
    resolve_uninstall_execution_context,
)
from lza_workbench.workspace.uninstall.models import (
    UninstallOptions,
    UninstallPlan,
    UninstallTarget,
    compute_uninstall_plan_digest,
    diff_uninstall_plans,
)
from lza_workbench.workspace.uninstall.retained import read_retained_resources_from_state


class UninstallPlanRequest(BaseModel):
    """Payload to request an uninstallation plan preview."""

    regions: list[str] = Field(default_factory=list)
    all_regions: bool = False
    accounts: list[str] = Field(default_factory=list)
    assume_role_name: str = "AWSAccelerator-PipelineRole"
    profiles_file: str | None = None
    skip_installer: bool = False
    skip_pipeline: bool = False


class UninstallApplyRequest(BaseModel):
    """Payload to apply uninstallation."""

    customer_slug_confirmation: str
    plan_digest: str | None = None
    allow_incomplete_discovery: bool = False
    regions: list[str] = Field(default_factory=list)
    all_regions: bool = False
    accounts: list[str] = Field(default_factory=list)
    assume_role_name: str = "AWSAccelerator-PipelineRole"
    profiles_file: str | None = None
    delete_s3_buckets: bool = False
    selected_bucket_names: list[str] | None = None
    delete_retained_resources: bool = False
    selected_retained_ids: list[str] | None = None
    skip_installer: bool = False
    skip_pipeline: bool = False


def _serialize_plan(plan: UninstallPlan) -> dict[str, Any]:
    return {
        "customerName": plan.customer_name,
        "customerSlug": plan.customer_slug,
        "acceleratorPrefix": plan.accelerator_prefix,
        "accounts": [
            {
                "accountId": acc.account_id,
                "name": acc.name,
                "isManagement": acc.is_management,
                "profile": acc.profile,
                "roleName": acc.role_name,
            }
            for acc in plan.accounts
        ],
        "regions": plan.regions,
        "stacks": [
            {
                "stackName": s.stack_name,
                "stackId": s.stack_id or "",
                "accountId": s.account_id,
                "accountName": s.account_name,
                "region": s.region,
                "creationTime": s.creation_time.isoformat() if s.creation_time else None,
                "terminationProtection": s.termination_protection,
                "isPipelineOrInstaller": s.is_pipeline_or_installer,
                "retainedResources": [
                    {
                        "logicalId": r.logical_id,
                        "physicalId": r.physical_id,
                        "resourceType": r.resource_type,
                    }
                    for r in s.retained_resources
                ],
            }
            for s in plan.stacks
        ],
        "s3Buckets": [
            {
                "bucketName": b.bucket_name,
                "accountId": b.account_id,
                "region": b.region,
                "actionStatus": b.action_status,
            }
            for b in plan.s3_buckets
        ],
        "retainedResources": [
            {
                "accountId": r.account_id,
                "region": r.region,
                "stackName": r.stack_name,
                "logicalId": r.logical_id,
                "physicalId": r.physical_id,
                "resourceType": r.resource_type,
                "actionStatus": r.action_status,
            }
            for r in plan.retained_resources
        ],
        "totalStacks": plan.total_stacks,
        "protectedStacks": plan.protected_stacks,
        "totalS3Buckets": plan.total_s3_buckets,
        "totalRetainedResources": plan.total_retained_resources,
        "hasDiscoveryFindings": plan.has_discovery_findings,
        "discoveryFindings": [
            {
                "scope": f.scope,
                "category": f.category,
                "message": f.message,
                "accountId": f.account_id,
                "region": f.region,
                "resource": f.resource,
            }
            for f in plan.discovery_findings
        ],
    }


# Track active uninstall thread to prevent concurrent runs
_active_uninstall_lock = threading.Lock()
_is_uninstall_running = False
_reviewed_plans: dict[Path, tuple[UninstallPlan, UninstallOptions]] = {}


def _verify_and_prepare_apply_plan(
    *,
    target_dir: Path,
    target: UninstallTarget,
    execution_context: Any,
    options: UninstallOptions,
    payload: UninstallApplyRequest,
) -> tuple[UninstallPlan, str]:
    reviewed_digest = (payload.plan_digest or "").strip()
    if not reviewed_digest:
        raise LzaError("Uninstall apply requires a reviewed plan_digest. Run preview first.")

    plan = build_uninstall_plan(
        target=target,
        execution_context=execution_context,
        options=options,
    )
    if payload.delete_s3_buckets and payload.selected_bucket_names is not None:
        known_buckets = {b.bucket_name for b in plan.s3_buckets}
        unknown_buckets = sorted({name for name in payload.selected_bucket_names if name not in known_buckets})
        if unknown_buckets:
            raise LzaError(
                "Selected S3 bucket(s) are not in the re-derived uninstall plan: "
                f"{', '.join(unknown_buckets)}. Re-run preview before applying."
            )
    if payload.delete_retained_resources and payload.selected_retained_ids is not None:
        known_retained = {r.physical_id for r in plan.retained_resources}
        unknown_retained = sorted({rid for rid in payload.selected_retained_ids if rid not in known_retained})
        if unknown_retained:
            raise LzaError(
                "Selected retained resource(s) are not in the re-derived uninstall plan: "
                f"{', '.join(unknown_retained)}. Re-run preview before applying."
            )
    recomputed_digest = compute_uninstall_plan_digest(
        plan,
        options,
        selected_bucket_names=payload.selected_bucket_names,
        selected_retained_ids=payload.selected_retained_ids,
    )
    if recomputed_digest != reviewed_digest:
        diff_summary = ""
        reviewed = _reviewed_plans.get(target_dir)
        if reviewed is not None:
            reviewed_plan, reviewed_opts = reviewed
            diff = diff_uninstall_plans(
                reviewed_plan,
                plan,
                reviewed_opts,
                options,
                current_bucket_names=payload.selected_bucket_names,
                current_retained_ids=payload.selected_retained_ids,
            )
            parts: list[str] = []
            if diff["added"]:
                parts.append(f"added: {', '.join(diff['added'])}")
            if diff["removed"]:
                parts.append(f"removed: {', '.join(diff['removed'])}")
            if parts:
                diff_summary = f" Differences: {'; '.join(parts)}."
        raise LzaError(
            "Uninstall plan digest mismatch: the deletion set changed since preview."
            f"{diff_summary} Re-run preview before applying."
        )

    if plan.discovery_findings and not payload.allow_incomplete_discovery:
        raise LzaError(
            f"Uninstall blocked: discovery reported {len(plan.discovery_findings)} "
            "incomplete discovery finding(s). Confirm the incomplete-discovery override "
            "or resolve the failures first."
        )

    if payload.delete_s3_buckets and payload.selected_bucket_names is not None:
        selected_set = set(payload.selected_bucket_names)
        plan.s3_buckets = [b for b in plan.s3_buckets if b.bucket_name in selected_set]

    final_digest = compute_uninstall_plan_digest(
        plan,
        options,
        selected_bucket_names=payload.selected_bucket_names,
        selected_retained_ids=payload.selected_retained_ids,
    )
    return plan, final_digest


def create_uninstall_router(workspace_dir: ActiveWorkspaceContext) -> APIRouter:
    router = APIRouter(tags=["uninstall"])

    @router.post("/api/uninstall/plan")
    def get_uninstall_plan_endpoint(
        payload: UninstallPlanRequest | None = None,
    ) -> dict[str, Any]:
        target_dir = workspace_dir.require_workspace_dir()
        resolved_payload = payload or UninstallPlanRequest()
        context = load_workspace_context(
            target_dir=target_dir,
            required_capabilities=(WorkspaceCapability.METADATA_VALID,),
            include_state=False,
        )

        execution_context = resolve_uninstall_execution_context(context.config.aws)

        options = UninstallOptions(
            dry_run=True,
            regions=resolved_payload.regions,
            all_regions=resolved_payload.all_regions,
            accounts=resolved_payload.accounts,
            assume_role_name=resolved_payload.assume_role_name,
            profiles_file=resolved_payload.profiles_file,
            skip_installer=resolved_payload.skip_installer,
            skip_pipeline=resolved_payload.skip_pipeline,
        )

        plan = build_uninstall_plan(
            target=UninstallTarget.from_workspace(context),
            execution_context=execution_context,
            options=options,
        )
        _reviewed_plans[target_dir] = (plan, options)
        default_digest = compute_uninstall_plan_digest(
            plan,
            UninstallOptions(
                dry_run=False,
                force=True,
                regions=options.regions,
                all_regions=options.all_regions,
                accounts=options.accounts,
                assume_role_name=options.assume_role_name,
                profiles_file=options.profiles_file,
                delete_s3_buckets=False,
                delete_retained_resources=bool(plan.retained_resources),
                skip_installer=options.skip_installer,
                skip_pipeline=options.skip_pipeline,
            ),
            selected_bucket_names=[],
        )
        serialized = _serialize_plan(plan)
        serialized["planDigest"] = default_digest

        return {
            "success": True,
            "plan": serialized,
        }

    @router.post("/api/uninstall/apply")
    def apply_uninstall_endpoint(payload: UninstallApplyRequest) -> dict[str, Any]:
        global _is_uninstall_running

        target_dir = workspace_dir.require_workspace_dir()
        workspace_dir.clear_cache()
        context = load_workspace_context(
            target_dir=target_dir,
            required_capabilities=(WorkspaceCapability.METADATA_VALID,),
            include_state=False,
        )

        # 1. Validate customer slug confirmation
        expected_slug = context.config.customer.slug.strip()
        provided_slug = (payload.customer_slug_confirmation or "").strip()
        if provided_slug != expected_slug:
            raise LzaError(
                f"Confirmation slug mismatch: Expected '{expected_slug}', got '{provided_slug}'."
            )

        options = UninstallOptions(
            dry_run=False,
            force=True,
            regions=payload.regions,
            all_regions=payload.all_regions,
            accounts=payload.accounts,
            assume_role_name=payload.assume_role_name,
            profiles_file=payload.profiles_file,
            delete_s3_buckets=payload.delete_s3_buckets,
            delete_retained_resources=payload.delete_retained_resources,
            skip_installer=payload.skip_installer,
            skip_pipeline=payload.skip_pipeline,
            allow_incomplete_discovery=payload.allow_incomplete_discovery,
        )

        target = UninstallTarget.from_workspace(context)

        with _active_uninstall_lock:
            if _is_uninstall_running:
                raise LzaError("An uninstallation execution is already currently running.")
            _is_uninstall_running = True

        def _run_worker():
            global _is_uninstall_running
            try:
                execute_uninstall(
                    target=target,
                    execution_context=execution_context,
                    plan=plan,
                    options=options,
                    selected_retained_ids=payload.selected_retained_ids,
                    expected_plan_digest=recomputed_digest,
                )
            finally:
                with _active_uninstall_lock:
                    _is_uninstall_running = False

        try:
            execution_context = resolve_uninstall_execution_context(context.config.aws)
            plan, recomputed_digest = _verify_and_prepare_apply_plan(
                target_dir=target_dir,
                target=target,
                execution_context=execution_context,
                options=options,
                payload=payload,
            )

            thread = threading.Thread(target=_run_worker, daemon=True)
            thread.start()
        except Exception:
            with _active_uninstall_lock:
                _is_uninstall_running = False
            raise

        return {
            "success": True,
            "status": "IN_PROGRESS",
            "message": "Uninstallation started successfully in the background.",
        }

    @router.get("/api/uninstall/progress")
    def get_uninstall_progress_endpoint() -> dict[str, Any]:
        global _is_uninstall_running
        target_dir = workspace_dir.require_workspace_dir()
        context = load_workspace_context(
            target_dir=target_dir,
            required_capabilities=(WorkspaceCapability.METADATA_VALID,),
            include_state=False,
        )
        target = UninstallTarget.from_workspace(context)

        progress = load_or_init_progress(target)
        retained_records = read_retained_resources_from_state(context.workspace_dir)

        status = progress.status
        if not _is_uninstall_running and status == "IN_PROGRESS":
            status = "INTERRUPTED"

        return {
            "isRunning": _is_uninstall_running,
            "status": status,
            "customerSlug": progress.customer_slug,
            "startedAt": progress.started_at,
            "completedAt": progress.completed_at,
            "deletedStacks": progress.deleted_stacks,
            "failedStacks": progress.failed_stacks,
            "deletedBuckets": progress.deleted_buckets,
            "failedBuckets": progress.failed_buckets,
            "deletedRetained": progress.deleted_retained,
            "failedRetained": progress.failed_retained,
            "retainedRemaining": progress.retained_resources_remaining,
            "retainedInState": [
                {
                    "accountId": r.account_id,
                    "region": r.region,
                    "stackName": r.stack_name,
                    "logicalId": r.logical_id,
                    "physicalId": r.physical_id,
                    "resourceType": r.resource_type,
                    "status": r.status,
                    "error": r.error,
                }
                for r in retained_records
            ],
            "error": progress.error,
        }

    @router.post("/api/uninstall/reset")
    def reset_uninstall_endpoint() -> dict[str, Any]:
        global _is_uninstall_running
        with _active_uninstall_lock:
            if _is_uninstall_running:
                raise LzaError("Cannot reset progress while uninstallation is actively executing.")
            target_dir = workspace_dir.require_workspace_dir()
            progress_file = target_dir / ".lza" / "uninstall-progress.json"
            if progress_file.is_file():
                try:
                    progress_file.unlink()
                except Exception:
                    pass
        return {"success": True, "message": "Uninstallation progress reset successfully."}

    return router


__all__ = ["create_uninstall_router"]
