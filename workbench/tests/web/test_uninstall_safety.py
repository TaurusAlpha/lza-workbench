"""Web API safety tests for uninstall plan digest binding and incomplete discovery."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import lza_workbench.interfaces.web.uninstall as web_uninstall
from lza_workbench.infrastructure.aws.session import AwsClientFactory
from lza_workbench.interfaces.web.app import create_app
from lza_workbench.workspace.schema import AwsConfig, CustomerConfig, WorkspaceConfig
from lza_workbench.workspace.uninstall.models import (
    UninstallAccountTarget,
    UninstallDiscoveryFinding,
    UninstallOptions,
    UninstallPlan,
    UninstallStack,
    compute_uninstall_plan_digest,
)


def _mock_workspace_context(slug: str = "acme"):
    config = WorkspaceConfig(
        customer=CustomerConfig(name="Acme Corp", slug=slug),
        aws=AwsConfig(region="eu-west-1", profile="acme-mgmt", account_id="111111111111"),
    )
    context = MagicMock()
    context.config = config
    context.workspace_dir = Path("/workspaces/acme")
    context.config_dir = Path("/workspaces/acme/aws-accelerator-config")
    return context


def _plan_with_stacks(
    stack_names: list[str],
    *,
    findings: list[UninstallDiscoveryFinding] | None = None,
) -> UninstallPlan:
    now = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    return UninstallPlan(
        customer_name="Acme Corp",
        customer_slug="acme",
        accelerator_prefix="AWSAccelerator",
        accounts=[
            UninstallAccountTarget(
                account_id="111111111111",
                name="Management",
                is_management=True,
                role_name="AWSAccelerator-PipelineRole",
            )
        ],
        regions=["eu-west-1"],
        stacks=[
            UninstallStack(
                stack_name=name,
                stack_id=f"arn:aws:cloudformation:eu-west-1:111111111111:stack/{name}/1",
                account_id="111111111111",
                account_name="Management",
                region="eu-west-1",
                creation_time=now,
            )
            for name in stack_names
        ],
        retained_resources=[],
        s3_buckets=[],
        discovery_findings=findings or [],
    )


def test_web_uninstall_apply_aborts_on_plan_digest_mismatch_with_diff() -> None:
    app = create_app(workspace_dir=Path("/workspaces/acme"))
    mock_ctx = _mock_workspace_context()
    reviewed_plan = _plan_with_stacks(["AWSAccelerator-OldStack"])
    rebuilt_plan = _plan_with_stacks(["AWSAccelerator-NewStack"])

    try:
        with (
            patch.object(web_uninstall, "load_workspace_context", return_value=mock_ctx),
            patch.object(
                AwsClientFactory, "validate_identity", return_value={"account": "111111111111"}
            ),
            patch.object(web_uninstall, "build_uninstall_plan", return_value=reviewed_plan),
        ):
            plan_resp = TestClient(app).post("/api/uninstall/plan", json={})

        assert plan_resp.status_code == 200
        reviewed_digest = plan_resp.json()["plan"]["planDigest"]
        assert reviewed_digest

        with (
            patch.object(web_uninstall, "load_workspace_context", return_value=mock_ctx),
            patch.object(
                AwsClientFactory, "validate_identity", return_value={"account": "111111111111"}
            ),
            patch.object(web_uninstall, "build_uninstall_plan", return_value=rebuilt_plan),
            patch.object(web_uninstall, "execute_uninstall") as mock_execute,
        ):
            apply_resp = TestClient(app).post(
                "/api/uninstall/apply",
                json={
                    "customer_slug_confirmation": "acme",
                    "plan_digest": reviewed_digest,
                },
            )

        assert apply_resp.status_code == 422
        message = apply_resp.json()["error"]["message"]
        assert "AWSAccelerator-NewStack" in message
        assert "AWSAccelerator-OldStack" in message
        mock_execute.assert_not_called()
    finally:
        web_uninstall._is_uninstall_running = False


def test_web_uninstall_apply_refuses_incomplete_discovery_without_override() -> None:
    app = create_app(workspace_dir=Path("/workspaces/acme"))
    mock_ctx = _mock_workspace_context()
    finding = UninstallDiscoveryFinding(
        scope="cloudformation",
        category="access_denied",
        message="AccessDenied listing stacks",
        account_id="222222222222",
        region="us-east-1",
    )
    plan_with_findings = _plan_with_stacks(["AWSAccelerator-Stage1"], findings=[finding])

    try:
        with (
            patch.object(web_uninstall, "load_workspace_context", return_value=mock_ctx),
            patch.object(
                AwsClientFactory, "validate_identity", return_value={"account": "111111111111"}
            ),
            patch.object(web_uninstall, "build_uninstall_plan", return_value=plan_with_findings),
        ):
            plan_resp = TestClient(app).post("/api/uninstall/plan", json={})

        assert plan_resp.status_code == 200
        plan_json = plan_resp.json()["plan"]
        assert plan_json["hasDiscoveryFindings"] is True
        assert len(plan_json["discoveryFindings"]) == 1
        reviewed_digest = plan_json["planDigest"]

        with (
            patch.object(web_uninstall, "load_workspace_context", return_value=mock_ctx),
            patch.object(
                AwsClientFactory, "validate_identity", return_value={"account": "111111111111"}
            ),
            patch.object(web_uninstall, "build_uninstall_plan", return_value=plan_with_findings),
            patch.object(web_uninstall, "execute_uninstall") as mock_execute,
        ):
            blocked_resp = TestClient(app).post(
                "/api/uninstall/apply",
                json={
                    "customer_slug_confirmation": "acme",
                    "plan_digest": reviewed_digest,
                    "allow_incomplete_discovery": False,
                },
            )

        assert blocked_resp.status_code == 422
        assert "incomplete" in blocked_resp.json()["error"]["message"].lower()
        mock_execute.assert_not_called()

        with (
            patch.object(web_uninstall, "load_workspace_context", return_value=mock_ctx),
            patch.object(
                AwsClientFactory, "validate_identity", return_value={"account": "111111111111"}
            ),
            patch.object(web_uninstall, "build_uninstall_plan", return_value=plan_with_findings),
            patch.object(web_uninstall, "execute_uninstall"),
            patch("threading.Thread") as mock_thread_cls,
        ):
            mock_thread = MagicMock()
            mock_thread_cls.return_value = mock_thread
            allowed_resp = TestClient(app).post(
                "/api/uninstall/apply",
                json={
                    "customer_slug_confirmation": "acme",
                    "plan_digest": reviewed_digest,
                    "allow_incomplete_discovery": True,
                },
            )

        assert allowed_resp.status_code == 200
        mock_thread.start.assert_called_once()
    finally:
        web_uninstall._is_uninstall_running = False


def test_web_uninstall_apply_rejects_unknown_selected_bucket() -> None:
    app = create_app(workspace_dir=Path("/workspaces/acme"))
    mock_ctx = _mock_workspace_context()
    plan = _plan_with_stacks(["AWSAccelerator-Stage1"])
    digest = compute_uninstall_plan_digest(
        plan,
        UninstallOptions(delete_s3_buckets=True),
        selected_bucket_names=["aws-accelerator-unknown-bucket"],
    )

    try:
        with (
            patch.object(web_uninstall, "load_workspace_context", return_value=mock_ctx),
            patch.object(
                AwsClientFactory, "validate_identity", return_value={"account": "111111111111"}
            ),
            patch.object(web_uninstall, "build_uninstall_plan", return_value=plan),
            patch.object(web_uninstall, "execute_uninstall") as mock_execute,
        ):
            resp = TestClient(app).post(
                "/api/uninstall/apply",
                json={
                    "customer_slug_confirmation": "acme",
                    "plan_digest": digest,
                    "delete_s3_buckets": True,
                    "selected_bucket_names": ["aws-accelerator-unknown-bucket"],
                },
            )

        assert resp.status_code == 422
        assert "aws-accelerator-unknown-bucket" in resp.json()["error"]["message"]
        mock_execute.assert_not_called()
    finally:
        web_uninstall._is_uninstall_running = False


def test_web_uninstall_apply_rejects_unknown_selected_retained_resource() -> None:
    app = create_app(workspace_dir=Path("/workspaces/acme"))
    mock_ctx = _mock_workspace_context()
    plan = _plan_with_stacks(["AWSAccelerator-Stage1"])
    digest = compute_uninstall_plan_digest(
        plan,
        UninstallOptions(delete_retained_resources=True),
        selected_retained_ids=["/aws/accelerator/unknown"],
    )

    try:
        with (
            patch.object(web_uninstall, "load_workspace_context", return_value=mock_ctx),
            patch.object(
                AwsClientFactory, "validate_identity", return_value={"account": "111111111111"}
            ),
            patch.object(web_uninstall, "build_uninstall_plan", return_value=plan),
            patch.object(web_uninstall, "execute_uninstall") as mock_execute,
        ):
            resp = TestClient(app).post(
                "/api/uninstall/apply",
                json={
                    "customer_slug_confirmation": "acme",
                    "plan_digest": digest,
                    "delete_retained_resources": True,
                    "selected_retained_ids": ["/aws/accelerator/unknown"],
                },
            )

        assert resp.status_code == 422
        assert "/aws/accelerator/unknown" in resp.json()["error"]["message"]
        mock_execute.assert_not_called()
    finally:
        web_uninstall._is_uninstall_running = False
