"""Pure unit tests for uninstall discovery findings, plan digest binding, and resume keys."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError

from lza_workbench.errors import LzaError
from lza_workbench.workspace.uninstall.executor import (
    execute_uninstall,
    load_or_init_progress,
)
from lza_workbench.workspace.uninstall.inventory import build_uninstall_plan
from lza_workbench.workspace.uninstall.models import (
    UninstallAccountTarget,
    UninstallDiscoveryFinding,
    UninstallOptions,
    UninstallPlan,
    UninstallRetainedResource,
    UninstallS3Bucket,
    UninstallStack,
    UninstallTarget,
    compute_uninstall_plan_digest,
)
from lza_workbench.workspace.uninstall.state import UninstallState


def _make_sample_plan(
    *,
    reverse_order: bool = False,
    findings: list[UninstallDiscoveryFinding] | None = None,
) -> UninstallPlan:
    accounts = [
        UninstallAccountTarget(account_id="111111111111", name="Mgmt", is_management=True),
        UninstallAccountTarget(account_id="222222222222", name="Workload", is_management=False),
    ]
    regions = ["eu-west-1", "us-east-1"]
    stacks = [
        UninstallStack(
            stack_name="AWSAccelerator-StageA",
            stack_id="arn:aws:cloudformation:eu-west-1:111111111111:stack/StageA/1",
            account_id="111111111111",
            account_name="Mgmt",
            region="eu-west-1",
            creation_time=datetime(2026, 1, 1, tzinfo=UTC),
        ),
        UninstallStack(
            stack_name="AWSAccelerator-StageB",
            stack_id="arn:aws:cloudformation:us-east-1:222222222222:stack/StageB/2",
            account_id="222222222222",
            account_name="Workload",
            region="us-east-1",
            creation_time=datetime(2026, 1, 2, tzinfo=UTC),
        ),
    ]
    buckets = [
        UninstallS3Bucket(
            bucket_name="aws-accelerator-logs-111111111111-eu-west-1",
            account_id="111111111111",
            region="eu-west-1",
        ),
        UninstallS3Bucket(
            bucket_name="aws-accelerator-config-222222222222-us-east-1",
            account_id="222222222222",
            region="us-east-1",
        ),
    ]
    retained = [
        UninstallRetainedResource(
            account_id="111111111111",
            region="eu-west-1",
            stack_name="AWSAccelerator-StageA",
            logical_id="LogA",
            physical_id="/aws/accelerator/a",
            resource_type="AWS::Logs::LogGroup",
        ),
        UninstallRetainedResource(
            account_id="222222222222",
            region="us-east-1",
            stack_name="AWSAccelerator-StageB",
            logical_id="KeyB",
            physical_id="arn:aws:kms:us-east-1:222222222222:key/b",
            resource_type="AWS::KMS::Key",
        ),
    ]
    if reverse_order:
        accounts = list(reversed(accounts))
        regions = list(reversed(regions))
        stacks = list(reversed(stacks))
        buckets = list(reversed(buckets))
        retained = list(reversed(retained))

    return UninstallPlan(
        customer_name="Acme Corp",
        customer_slug="acme",
        accelerator_prefix="AWSAccelerator",
        accounts=accounts,
        regions=regions,
        stacks=stacks,
        retained_resources=retained,
        s3_buckets=buckets,
        discovery_findings=findings or [],
    )


def test_plan_digest_stable_across_ordering() -> None:
    opts = UninstallOptions(delete_s3_buckets=True, delete_retained_resources=True)
    plan_a = _make_sample_plan(reverse_order=False)
    plan_b = _make_sample_plan(reverse_order=True)

    digest_a = compute_uninstall_plan_digest(
        plan_a,
        opts,
        selected_bucket_names=[
            "aws-accelerator-logs-111111111111-eu-west-1",
            "aws-accelerator-config-222222222222-us-east-1",
        ],
        selected_retained_ids=[
            "/aws/accelerator/a",
            "arn:aws:kms:us-east-1:222222222222:key/b",
        ],
    )
    digest_b = compute_uninstall_plan_digest(
        plan_b,
        opts,
        selected_bucket_names=[
            "aws-accelerator-config-222222222222-us-east-1",
            "aws-accelerator-logs-111111111111-eu-west-1",
        ],
        selected_retained_ids=[
            "arn:aws:kms:us-east-1:222222222222:key/b",
            "/aws/accelerator/a",
        ],
    )

    assert len(digest_a) == 64
    assert digest_a == digest_b


def test_plan_digest_ignores_volatile_fields() -> None:
    opts = UninstallOptions(delete_s3_buckets=True, delete_retained_resources=True)
    plan_a = _make_sample_plan()
    plan_b = _make_sample_plan()
    plan_b.stacks[0].creation_time = datetime(2027, 6, 15, tzinfo=UTC)
    plan_b.stacks[0].termination_protection = True
    plan_b.stacks[0].account_name = "DifferentDisplayName"
    plan_b.s3_buckets[0].action_status = "DELETED"
    plan_b.retained_resources[0].action_status = "DELETED"

    assert compute_uninstall_plan_digest(plan_a, opts) == compute_uninstall_plan_digest(plan_b, opts)


@pytest.mark.parametrize(
    "mutation",
    [
        "accounts",
        "regions",
        "stack_name",
        "stack_id",
        "selected_buckets",
        "selected_retained",
        "delete_s3_buckets",
        "delete_retained_resources",
        "skip_installer",
        "skip_pipeline",
        "accelerator_prefix",
    ],
)
def test_plan_digest_sensitive_to_every_set_member(mutation: str) -> None:
    base_plan = _make_sample_plan()
    base_opts = UninstallOptions(delete_s3_buckets=True, delete_retained_resources=True)
    base_buckets = ["aws-accelerator-logs-111111111111-eu-west-1"]
    base_retained = ["/aws/accelerator/a"]
    base_digest = compute_uninstall_plan_digest(
        base_plan,
        base_opts,
        selected_bucket_names=base_buckets,
        selected_retained_ids=base_retained,
    )

    plan = _make_sample_plan()
    opts = UninstallOptions(delete_s3_buckets=True, delete_retained_resources=True)
    buckets = list(base_buckets)
    retained = list(base_retained)

    if mutation == "accounts":
        plan.accounts.append(UninstallAccountTarget(account_id="333333333333", name="Extra"))
    elif mutation == "regions":
        plan.regions.append("ap-southeast-1")
    elif mutation == "stack_name":
        plan.stacks[0].stack_name = "AWSAccelerator-StageA-Renamed"
    elif mutation == "stack_id":
        plan.stacks[0].stack_id = "arn:aws:cloudformation:eu-west-1:111111111111:stack/StageA/999"
    elif mutation == "selected_buckets":
        buckets.append("aws-accelerator-config-222222222222-us-east-1")
    elif mutation == "selected_retained":
        retained.append("arn:aws:kms:us-east-1:222222222222:key/b")
    elif mutation == "delete_s3_buckets":
        opts = UninstallOptions(delete_s3_buckets=False, delete_retained_resources=True)
    elif mutation == "delete_retained_resources":
        opts = UninstallOptions(delete_s3_buckets=True, delete_retained_resources=False)
    elif mutation == "skip_installer":
        opts = UninstallOptions(
            delete_s3_buckets=True, delete_retained_resources=True, skip_installer=True
        )
    elif mutation == "skip_pipeline":
        opts = UninstallOptions(
            delete_s3_buckets=True, delete_retained_resources=True, skip_pipeline=True
        )
    elif mutation == "accelerator_prefix":
        plan.accelerator_prefix = "CustomPrefix"

    mutated_digest = compute_uninstall_plan_digest(
        plan,
        opts,
        selected_bucket_names=buckets,
        selected_retained_ids=retained,
    )
    assert mutated_digest != base_digest


def test_execute_uninstall_refuses_when_discovery_findings_exist(tmp_path: Path) -> None:
    record_dir = tmp_path / "records"
    target = UninstallTarget(
        customer_name="Acme",
        customer_slug="acme",
        management_account_id="111111111111",
        record_dir=record_dir,
    )
    plan = _make_sample_plan(
        findings=[
            UninstallDiscoveryFinding(
                scope="cloudformation",
                category="access_denied",
                message="AccessDenied listing stacks",
                account_id="222222222222",
                region="us-east-1",
            )
        ]
    )

    class DummyExecContext:
        identity = {"account": "111111111111"}
        account_id = "111111111111"
        factory = None

    with (
        patch("lza_workbench.workspace.uninstall.executor.delete_cloudformation_stack") as mock_del,
        pytest.raises(LzaError, match="incomplete"),
    ):
        execute_uninstall(
            target=target,
            execution_context=DummyExecContext(),  # type: ignore
            plan=plan,
            options=UninstallOptions(dry_run=False, force=True, allow_incomplete_discovery=False),
        )

    mock_del.assert_not_called()


def test_execute_uninstall_records_incomplete_discovery_override(tmp_path: Path) -> None:
    record_dir = tmp_path / "records"
    target = UninstallTarget(
        customer_name="Acme",
        customer_slug="acme",
        management_account_id="111111111111",
        record_dir=record_dir,
    )
    plan = _make_sample_plan(
        findings=[
            UninstallDiscoveryFinding(
                scope="s3",
                category="throttling",
                message="SlowDown listing buckets",
                account_id="222222222222",
                region="us-east-1",
            )
        ]
    )

    class MockFactory:
        def for_region(self, region: str) -> MockFactory:
            return self

        def for_account(self, account_id: str, role_name: str, region: str) -> MockFactory:
            return self

        def get_client(self, service: str) -> object:
            return object()

    class MockExecContext:
        identity = {"account": "111111111111"}
        account_id = "111111111111"
        factory = MockFactory()

    with patch("lza_workbench.workspace.uninstall.executor.delete_cloudformation_stack"):
        progress = execute_uninstall(
            target=target,
            execution_context=MockExecContext(),  # type: ignore
            plan=plan,
            options=UninstallOptions(dry_run=False, force=True, allow_incomplete_discovery=True),
        )

    assert progress.incomplete_discovery_override is True
    assert len(progress.discovery_findings) == 1

    persisted_progress = load_or_init_progress(target)
    assert persisted_progress.incomplete_discovery_override is True
    assert len(persisted_progress.discovery_findings) == 1

    persisted_state = UninstallState.model_validate_json(
        (record_dir / "retained-resources.json").read_text(encoding="utf-8")
    )
    assert persisted_state.incomplete_discovery_override is True
    assert persisted_state.discovery_findings_count == 1


def test_execute_uninstall_resume_key_distinguishes_account_and_region(tmp_path: Path) -> None:
    record_dir = tmp_path / "records"
    target = UninstallTarget(
        customer_name="Acme",
        customer_slug="acme",
        management_account_id="111111111111",
        record_dir=record_dir,
    )
    plan = UninstallPlan(
        customer_name="Acme",
        customer_slug="acme",
        accelerator_prefix="AWSAccelerator",
        accounts=[
            UninstallAccountTarget(account_id="111111111111", name="Mgmt", is_management=True),
            UninstallAccountTarget(account_id="222222222222", name="Workload", is_management=False),
        ],
        regions=["eu-west-1", "us-east-1"],
        stacks=[
            UninstallStack(
                stack_name="AWSAccelerator-Shared",
                account_id="111111111111",
                account_name="Mgmt",
                region="eu-west-1",
            ),
            UninstallStack(
                stack_name="AWSAccelerator-Shared",
                account_id="222222222222",
                account_name="Workload",
                region="us-east-1",
            ),
        ],
        retained_resources=[],
        s3_buckets=[],
    )

    deleted_calls: list[str] = []

    class MockFactory:
        def __init__(self, label: str = "mgmt") -> None:
            self.label = label

        def for_region(self, region: str) -> MockFactory:
            return MockFactory(f"111111111111:{region}")

        def for_account(self, account_id: str, role_name: str, region: str) -> MockFactory:
            return MockFactory(f"{account_id}:{region}")

        def get_client(self, service: str) -> str:
            return self.label

    class MockExecContext:
        identity = {"account": "111111111111"}
        account_id = "111111111111"
        factory = MockFactory()

    def fake_delete(*, client: str, stack_name: str) -> None:
        deleted_calls.append(f"{client}:{stack_name}")
        if client.startswith("222222222222"):
            raise KeyboardInterrupt("Crash on second stack")

    with (
        patch(
            "lza_workbench.workspace.uninstall.executor.delete_cloudformation_stack",
            side_effect=fake_delete,
        ),
        pytest.raises(KeyboardInterrupt),
    ):
        execute_uninstall(
            target=target,
            execution_context=MockExecContext(),  # type: ignore
            plan=plan,
            options=UninstallOptions(dry_run=False, force=True),
        )

    assert deleted_calls == [
        "111111111111:eu-west-1:AWSAccelerator-Shared",
        "222222222222:us-east-1:AWSAccelerator-Shared",
    ]
    deleted_calls.clear()

    with patch(
        "lza_workbench.workspace.uninstall.executor.delete_cloudformation_stack",
        side_effect=lambda *, client, stack_name: deleted_calls.append(f"{client}:{stack_name}"),
    ):
        progress = execute_uninstall(
            target=target,
            execution_context=MockExecContext(),  # type: ignore
            plan=plan,
            options=UninstallOptions(dry_run=False, force=True),
        )

    assert deleted_calls == ["222222222222:us-east-1:AWSAccelerator-Shared"]
    assert progress.deleted_stack_keys == [
        "111111111111:eu-west-1:AWSAccelerator-Shared",
        "222222222222:us-east-1:AWSAccelerator-Shared",
    ]


def test_build_uninstall_plan_records_discovery_findings() -> None:
    target = UninstallTarget(
        customer_name="Acme",
        customer_slug="acme",
        management_account_id="111111111111",
        home_region="eu-west-1",
    )
    options = UninstallOptions(regions=["eu-west-1"], max_workers=1)

    class MockFactory:
        def for_region(self, region: str) -> MockFactory:
            return self

        def for_account(self, account_id: str, role_name: str, region: str) -> MockFactory:
            raise ClientError(
                {"Error": {"Code": "ExpiredToken", "Message": "Token expired"}},
                "AssumeRole",
            )

        def get_client(self, service: str) -> object:
            return object()

    class MockExecContext:
        identity = {"account": "111111111111"}
        account_id = "111111111111"
        factory = MockFactory()

    with (
        patch(
            "lza_workbench.workspace.uninstall.inventory.list_organization_accounts",
            side_effect=ClientError(
                {"Error": {"Code": "AccessDeniedException", "Message": "Denied org"}},
                "ListAccounts",
            ),
        ),
        patch(
            "lza_workbench.workspace.uninstall.inventory.list_matching_stacks",
            return_value=[{"StackName": "AWSAccelerator-Stage1", "StackId": "id-1"}],
        ),
        patch(
            "lza_workbench.workspace.uninstall.inventory.get_stack_resources",
            side_effect=ClientError(
                {"Error": {"Code": "Throttling", "Message": "Rate exceeded"}},
                "ListStackResources",
            ),
        ),
        patch(
            "lza_workbench.workspace.uninstall.inventory.list_buckets_by_prefix",
            side_effect=RuntimeError("Unexpected S3 failure"),
        ),
    ):
        plan = build_uninstall_plan(
            target=target,
            execution_context=MockExecContext(),  # type: ignore
            options=options,
        )

    assert plan.has_discovery_findings is True
    categories = {f.scope: f.category for f in plan.discovery_findings}
    assert categories["organizations"] == "access_denied"
    assert categories["stack_resources"] == "throttling"
    assert categories["s3"] == "unexpected_error"
