"""CLI tests for `lza uninstall --plan-digest` verification and dry-run behavior."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from lza_workbench.interfaces.cli import main
from lza_workbench.workspace.persistence import load_workspace_config, write_workspace_config
from lza_workbench.workspace.uninstall.models import (
    UninstallAccountTarget,
    UninstallOptions,
    UninstallPlan,
    UninstallProgress,
    UninstallStack,
    compute_uninstall_plan_digest,
)


def _sample_plan(stack_names: list[str]) -> UninstallPlan:
    now = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    return UninstallPlan(
        customer_name="Acme Corp",
        customer_slug="acme",
        accelerator_prefix="AWSAccelerator",
        accounts=[
            UninstallAccountTarget(account_id="111111111111", name="Management", is_management=True)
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
    )


def _mock_exec_context() -> MagicMock:
    ctx = MagicMock()
    ctx.identity = {"account": "111111111111", "arn": "arn:aws:iam::111111111111:root"}
    ctx.account_id = "111111111111"
    return ctx


def _configure_workspace(ws_dir: Path) -> None:
    config = load_workspace_config(ws_dir)
    config.aws.account_id = "111111111111"
    write_workspace_config(ws_dir, config)


def test_cli_uninstall_plan_digest_match_proceeds_to_confirmation(
    initialized_workspace: Path,
) -> None:
    _configure_workspace(initialized_workspace)
    plan = _sample_plan(["AWSAccelerator-Stage1"])
    expected_digest = compute_uninstall_plan_digest(plan, UninstallOptions())
    completed = UninstallProgress(
        customer_slug=plan.customer_slug,
        started_at="2026-03-01T10:00:00Z",
        status="COMPLETED",
    )

    with (
        patch(
            "lza_workbench.interfaces.cli.uninstall.resolve_uninstall_execution_context",
            return_value=_mock_exec_context(),
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall.build_uninstall_plan",
            return_value=plan,
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall._confirm_uninstall_interactive",
        ) as mock_confirm,
        patch(
            "lza_workbench.interfaces.cli.uninstall.execute_uninstall",
            return_value=completed,
        ) as mock_execute,
    ):
        result = main(
            [
                "uninstall",
                "--workspace-dir",
                str(initialized_workspace),
                "--plan-digest",
                expected_digest,
            ]
        )

    assert result == 0
    mock_confirm.assert_called_once()
    mock_execute.assert_called_once()


def test_cli_uninstall_plan_digest_mismatch_aborts_and_deletes_nothing(
    initialized_workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _configure_workspace(initialized_workspace)
    plan_v1 = _sample_plan(["AWSAccelerator-OldStack"])
    plan_v2 = _sample_plan(["AWSAccelerator-NewStack"])

    with (
        patch(
            "lza_workbench.interfaces.cli.uninstall.resolve_uninstall_execution_context",
            return_value=_mock_exec_context(),
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall.build_uninstall_plan",
            return_value=plan_v1,
        ),
    ):
        dry_rc = main(
            [
                "uninstall",
                "--workspace-dir",
                str(initialized_workspace),
                "--dry-run",
            ]
        )

    assert dry_rc == 0
    dry_out = capsys.readouterr().out
    match = re.search(r"Plan Digest:\s*([0-9a-f]{64})", dry_out)
    assert match is not None
    digest_v1 = match.group(1)

    with (
        patch(
            "lza_workbench.interfaces.cli.uninstall.resolve_uninstall_execution_context",
            return_value=_mock_exec_context(),
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall.build_uninstall_plan",
            return_value=plan_v2,
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall.execute_uninstall",
        ) as mock_execute,
    ):
        apply_rc = main(
            [
                "uninstall",
                "--workspace-dir",
                str(initialized_workspace),
                "--plan-digest",
                digest_v1,
                "--force",
            ]
        )

    assert apply_rc == 1
    mock_execute.assert_not_called()
    err_out = capsys.readouterr().out
    assert "mismatch" in err_out.lower()
    assert "AWSAccelerator-NewStack" in err_out
    assert "AWSAccelerator-OldStack" in err_out


def test_cli_uninstall_dry_run_with_matching_plan_digest(
    initialized_workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _configure_workspace(initialized_workspace)
    plan = _sample_plan(["AWSAccelerator-Stage1"])
    expected_digest = compute_uninstall_plan_digest(plan, UninstallOptions())

    with (
        patch(
            "lza_workbench.interfaces.cli.uninstall.resolve_uninstall_execution_context",
            return_value=_mock_exec_context(),
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall.build_uninstall_plan",
            return_value=plan,
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall.execute_uninstall",
        ) as mock_execute,
    ):
        rc = main(
            [
                "uninstall",
                "--workspace-dir",
                str(initialized_workspace),
                "--dry-run",
                "--plan-digest",
                expected_digest,
            ]
        )

    assert rc == 0
    mock_execute.assert_not_called()
    out = capsys.readouterr().out
    assert f"Plan Digest: {expected_digest}" in out
    assert "match" in out.lower()


def test_cli_uninstall_dry_run_with_mismatching_plan_digest(
    initialized_workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _configure_workspace(initialized_workspace)
    plan = _sample_plan(["AWSAccelerator-Stage1"])

    with (
        patch(
            "lza_workbench.interfaces.cli.uninstall.resolve_uninstall_execution_context",
            return_value=_mock_exec_context(),
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall.build_uninstall_plan",
            return_value=plan,
        ),
        patch(
            "lza_workbench.interfaces.cli.uninstall.execute_uninstall",
        ) as mock_execute,
    ):
        rc = main(
            [
                "uninstall",
                "--workspace-dir",
                str(initialized_workspace),
                "--dry-run",
                "--plan-digest",
                "0" * 64,
            ]
        )

    assert rc == 1
    mock_execute.assert_not_called()
    out = capsys.readouterr().out
    assert "mismatch" in out.lower()
