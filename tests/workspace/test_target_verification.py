"""Contract checks for AWS context verification against a customer target."""

from __future__ import annotations

import pytest

from lza_workbench.errors import LzaError
from lza_workbench.infrastructure.aws.session import AwsClientFactory, AwsExecutionContext
from lza_workbench.workspace.schema import CustomerConfig, CustomerEnvironmentTarget
from lza_workbench.workspace.target_verification import verify_customer_aws_context


def _target(account_id: str | None, region: str = "eu-west-1") -> CustomerEnvironmentTarget:
    return CustomerEnvironmentTarget(
        customer=CustomerConfig(name="Acme", slug="acme"),
        account_id=account_id,
        region=region,
    )


def _aws_context(identity: dict[str, str] | None, region: str = "eu-west-1") -> AwsExecutionContext:
    return AwsExecutionContext(
        region=region,
        factory=AwsClientFactory(profile="acme-mgmt", region=region),
        identity=identity,
        error=None if identity is not None else "Expired credentials",
    )


def test_verify_customer_aws_context_accepts_matching_account_and_region() -> None:
    verify_customer_aws_context(
        target=_target("111111111111"),
        aws_context=_aws_context({"account": "111111111111"}),
    )


@pytest.mark.parametrize(
    ("expected_account", "identity", "expected_message", "remediation"),
    [
        (
            None,
            {"account": "111111111111"},
            "Expected account is unset, STS account is 111111111111",
            "Set aws.account_id",
        ),
        (
            "111111111111",
            None,
            "Expected account 111111111111, STS account unavailable",
            "authenticate",
        ),
        (
            "111111111111",
            {"arn": "some-arn"},
            "Expected account 111111111111, STS account unavailable",
            "aws.profile",
        ),
        (
            "111111111111",
            {"account": "222222222222"},
            "Expected account 111111111111, STS account 222222222222",
            "aws.account_id",
        ),
    ],
)
def test_verify_customer_aws_context_rejects_unverified_account(
    expected_account: str | None,
    identity: dict[str, str] | None,
    expected_message: str,
    remediation: str,
) -> None:
    with pytest.raises(LzaError, match=expected_message) as exc:
        verify_customer_aws_context(
            target=_target(expected_account), aws_context=_aws_context(identity),
        )

    assert remediation in str(exc.value)


@pytest.mark.parametrize(
    ("expected_region", "resolved_region", "expected_message"),
    [
        ("eu-west-1", "us-east-1", "Expected home region eu-west-1, resolved AWS region us-east-1"),
        ("eu-west-1", "", "Expected home region eu-west-1, resolved AWS region unavailable"),
        ("", "eu-west-1", "Expected home region unset, resolved AWS region eu-west-1"),
    ],
)
def test_verify_customer_aws_context_rejects_unverified_region(
    expected_region: str,
    resolved_region: str,
    expected_message: str,
) -> None:
    with pytest.raises(LzaError, match=expected_message) as exc:
        verify_customer_aws_context(
            target=_target("111111111111", expected_region),
            aws_context=_aws_context({"account": "111111111111"}, resolved_region),
        )

    assert "Check aws.region in lza-workspace.yaml" in str(exc.value)
