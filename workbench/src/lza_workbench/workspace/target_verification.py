"""Verify an AWS execution context against the configured customer target."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lza_workbench.errors import LzaError

if TYPE_CHECKING:
    from lza_workbench.infrastructure.aws.session import AwsExecutionContext
    from lza_workbench.workspace.schema import CustomerEnvironmentTarget


def verify_management_account(
    *,
    expected_account_id: str | None,
    aws_context: AwsExecutionContext,
) -> None:
    actual_account_id = (aws_context.account_id or "").strip() or "unavailable"
    if expected_account_id is None or not expected_account_id.strip():
        raise LzaError(
            "AWS management account verification failed. "
            f"Expected account is unset, STS account is {actual_account_id}. "
            "Set aws.account_id in lza-workspace.yaml to the installation's management account ID."
        )

    try:
        aws_context.require_live(expected_account_id=expected_account_id)
    except LzaError as exc:
        raise LzaError(
            "AWS management account verification failed. "
            f"Expected account {expected_account_id}, STS account {actual_account_id}. "
            "Select and authenticate the management account's AWS profile. "
            "Check aws.profile and any aws.role_arn in lza-workspace.yaml, "
            "and correct aws.account_id if the configured management account is wrong."
        ) from exc


def verify_customer_aws_context(
    *,
    target: CustomerEnvironmentTarget,
    aws_context: AwsExecutionContext,
) -> None:
    """Check an already-resolved context without making another AWS request."""
    verify_management_account(expected_account_id=target.account_id, aws_context=aws_context)

    expected_region = target.region.strip() or "unset"
    actual_region = (aws_context.region or "").strip() or "unavailable"
    if not target.region.strip() or aws_context.region != target.region:
        raise LzaError(
            "AWS home region verification failed. "
            f"Expected home region {expected_region}, resolved AWS region {actual_region}. "
            "Check aws.region in lza-workspace.yaml and resolve the AWS context in the "
            "installation's home region."
        )
