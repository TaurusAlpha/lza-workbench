"""Publish a synthetic observation history to a local registry."""

import argparse
import json
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx2
from pydantic import ValidationError

from lza_registry.snapshot_schema import ObservationOutcome, SnapshotIntake

CUSTOMER_ID = "demo"
ACCOUNT_ID = "111111111111"
REGION = "eu-west-1"
STACK_NAME = "AWSAccelerator-InstallerStack"
STACK_ID = (
    f"arn:aws:cloudformation:{REGION}:{ACCOUNT_ID}:stack/{STACK_NAME}/"
    "11111111-1111-4111-8111-111111111111"
)
RESOURCE_FIELDS = (
    "installer_stack",
    "configuration_repository",
    "installer_pipeline",
    "configuration_pipeline",
)

EXPECTED_CHANGES = (
    (3, "INFO", "Version change (configured)"),
    (5, "INFO", "Version change (deployed)"),
    (6, "WARNING", "Configuration pipeline failed"),
    (8, "INFO", "Configuration pipeline recovered"),
    (11, "WARNING", "Stack reached rollback complete"),
    (12, "WARNING", "Installer pipeline absent"),
    (13, "INFO", "Installer pipeline reappeared"),
    (14, "INFO", "Repository type and location changed together"),
)


class DemoError(Exception):
    pass


def build_snapshots(customer_id: str, stack_id: str, now: datetime) -> list[SnapshotIntake]:
    state = {
        "schema_version": 2,
        "customer_id": customer_id,
        "management_account_id": ACCOUNT_ID,
        "home_region": REGION,
        "configured_lza_version": "v1.16.0",
        "deployed_lza_version": "v1.16.0",
        "installer_stack": {"name": STACK_NAME, "stack_id": stack_id, "status": "UPDATE_COMPLETE"},
        "configuration_repository": {"type": "codecommit", "location": "aws-accelerator-config"},
        "installer_pipeline": {
            "name": "AWSAccelerator-Installer",
            "execution_id": "exec-i-1",
            "status": "Succeeded",
        },
        "configuration_pipeline": {
            "name": "AWSAccelerator-Pipeline",
            "execution_id": "exec-c-1",
            "status": "Succeeded",
        },
    }
    steps = (
        {},
        {
            "installer_pipeline": {"execution_id": "exec-i-2"},
            "configuration_pipeline": {"execution_id": "exec-c-2"},
        },
        {"configured_lza_version": "v1.17.0"},
        {
            "installer_stack": {"status": "UPDATE_IN_PROGRESS"},
            "configuration_pipeline": {"status": "InProgress", "execution_id": "exec-c-3"},
        },
        {
            "installer_stack": {"status": "UPDATE_COMPLETE"},
            "deployed_lza_version": "v1.17.0",
            "configuration_pipeline": {"status": "Succeeded"},
        },
        {"configuration_pipeline": {"status": "Failed", "execution_id": "exec-c-4"}},
        {"configuration_pipeline": {"execution_id": "exec-c-5"}},
        {"configuration_pipeline": {"status": "Succeeded", "execution_id": "exec-c-6"}},
        {
            "configuration_pipeline": {
                "outcome": ObservationOutcome.ACCESS_DENIED,
                "status": None,
                "execution_id": None,
            },
        },
        {
            "configuration_pipeline": {
                "outcome": ObservationOutcome.OBSERVED,
                "status": "Succeeded",
                "execution_id": "exec-c-7",
            },
        },
        {"installer_stack": {"status": "UPDATE_ROLLBACK_COMPLETE"}},
        {
            "installer_pipeline": {
                "outcome": ObservationOutcome.ABSENT,
                "status": None,
                "execution_id": None,
            },
        },
        {
            "installer_pipeline": {
                "outcome": ObservationOutcome.OBSERVED,
                "status": "Succeeded",
                "execution_id": "exec-i-3",
            },
        },
        {"configuration_repository": {"type": "s3", "location": "demo-observed-changes-bucket"}},
        {
            "installer_stack": {
                "outcome": ObservationOutcome.COLLECTION_FAILED,
                "status": None,
                "stack_id": None,
            },
        },
    )
    snapshots = []
    for index, step in enumerate(steps):
        for key, value in step.items():
            if isinstance(value, dict):
                state[key] = state[key] | value
            else:
                state[key] = value
        payload = state.copy()
        timestamp = now - timedelta(minutes=len(steps) - index - 1)
        for name in RESOURCE_FIELDS:
            resource = state[name].copy()
            outcome = resource.pop("outcome", ObservationOutcome.OBSERVED)
            resource["observation"] = {
                "outcome": outcome,
                "observed_at": timestamp
                if outcome in (ObservationOutcome.OBSERVED, ObservationOutcome.ABSENT)
                else None,
                "last_attempt_at": timestamp,
            }
            payload[name] = resource
        payload["collection_started_at"] = timestamp - timedelta(seconds=30)
        snapshots.append(SnapshotIntake.model_validate(payload))
    return snapshots


def loopback_url(value: str) -> httpx2.URL:
    try:
        url = httpx2.URL(value)
    except httpx2.InvalidURL:
        raise DemoError("Supply a valid loopback HTTP or HTTPS URL with --url.") from None
    if url.scheme not in {"http", "https"} or url.host not in {"127.0.0.1", "localhost", "::1"}:
        raise DemoError("--url must use HTTP or HTTPS with 127.0.0.1, localhost, or [::1].")
    if url.userinfo or url.query or url.fragment:
        raise DemoError("--url must be a base URL without credentials, a query, or a fragment.")
    return url.copy_with(host="127.0.0.1") if url.host == "localhost" else url


def require_success(response: httpx2.Response, action: str) -> None:
    if response.is_success:
        return
    try:
        detail = response.json()
    except ValueError:
        detail = response.text
    if isinstance(detail, dict):
        detail = detail.get("detail", detail)
    message = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
    raise DemoError(f"{action} (HTTP {response.status_code}): {message or 'No response detail'}")


def format_changes(page: dict) -> str:
    items = page["items"]
    lines = [f"{'Category':<25} {'Field':<32} {'Severity':<8} Previous -> Current"]
    for change in items:
        lines.append(
            f"{change['category']:<25} {change['field']:<32} {change['severity']:<8} "
            f"{change['previous_value']} -> {change['current_value']}"
        )
    actual = Counter(change["severity"] for change in items)
    expected = Counter(severity for _, severity, _ in EXPECTED_CHANGES)
    lines.extend(("", "Expected changes by snapshot:"))
    lines.extend(
        f"  {step:>2}  {severity:<8} {description}"
        for step, severity, description in EXPECTED_CHANGES
    )
    lines.extend(
        (
            "",
            f"{'':<8} {'Total':>5} {'WARNING':>8} {'INFO':>5}",
            f"{'Expected':<8} {len(EXPECTED_CHANGES):>5} "
            f"{expected['WARNING']:>8} {expected['INFO']:>5}",
            f"{'Actual':<8} {page['total']:>5} {actual['WARNING']:>8} {actual['INFO']:>5}",
            "Severity counts match."
            if page["total"] == len(items) and actual == expected
            else "Severity counts do not match or the response is incomplete.",
            "Expected final stack: stale, with last known status UPDATE_ROLLBACK_COMPLETE.",
        )
    )
    return "\n".join(lines)


def seed_demo(
    client: httpx2.Client,
    customer_id: str,
    stack_id: str,
    snapshots: list[SnapshotIntake],
) -> str:
    customer = client.post(
        "api/v1/customers",
        json={
            "id": customer_id,
            "display_name": "Demo (synthetic data)",
            "expected_management_account_id": ACCOUNT_ID,
            "expected_home_region": REGION,
            "expected_installer_stack_name": STACK_NAME,
        },
    )
    require_success(customer, "Could not register demo customer; choose a fresh --customer-id")
    generations = client.get(f"api/v1/customers/{customer_id}/generations")
    require_success(generations, "Could not read the initial generation")
    generation_id = generations.json()[0]["id"]

    for step, snapshot in enumerate(snapshots, start=1):
        response = client.post(
            f"api/v1/customers/{customer_id}/snapshots",
            json=snapshot.model_dump(mode="json"),
        )
        require_success(response, f"Could not publish snapshot {step} of {len(snapshots)}")

    response = client.get(
        f"api/v1/customers/{customer_id}/generations/{generation_id}/changes",
        params={"limit": 200},
    )
    require_success(response, "Could not read demo changes")
    return f"Customer: {customer_id}\nStack: {stack_id}\n{format_changes(response.json())}"


def close_demo(client: httpx2.Client, customer_id: str) -> str:
    response = client.get(f"api/v1/customers/{customer_id}")
    require_success(response, "Could not look up demo customer")
    customer = response.json()
    if any(
        customer.get(field) != value
        for field, value in (
            ("expected_management_account_id", ACCOUNT_ID),
            ("expected_home_region", REGION),
            ("expected_installer_stack_name", STACK_NAME),
        )
    ):
        raise DemoError("Refusing to close a customer that does not match the synthetic demo.")
    generations = client.get(f"api/v1/customers/{customer_id}/generations")
    require_success(generations, "Could not list demo generations")
    active = next((item for item in generations.json() if item["status"] == "ACTIVE"), None)
    if active is None:
        raise DemoError("The demo customer has no active generation.")
    response = client.post(
        f"api/v1/customers/{customer_id}/generations/{active['id']}/close",
        json={"reason": "Synthetic observed-changes demo complete"},
    )
    require_success(response, "Could not close demo generation")
    result = response.json()
    return f"{customer_id} / {result['id']}: {result['status']} at {result['closed_at']}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8081", help="Loopback registry base URL")
    parser.add_argument("--token-env", default="REGISTRY_ADMIN_TOKEN", help="Token variable name")
    parser.add_argument("--customer-id", help="Customer ID (randomly generated unless supplied)")
    parser.add_argument(
        "--close", action="store_true", help="Close the customer's active generation"
    )
    args = parser.parse_args()
    if args.close and not args.customer_id:
        parser.error("--customer-id is required with --close")
    customer_id = args.customer_id or f"demo-{uuid4().hex[:8]}"
    stack_id = STACK_ID.rsplit("/", 1)[0] + f"/{uuid4()}"
    token = os.environ.get(args.token_env)
    if not token:
        parser.error(f"Set {args.token_env} to the local registry administrator token and rerun.")
    if not token.isascii() or not token.isprintable() or any(char.isspace() for char in token):
        parser.error(
            "The administrator token must contain only printable non-space ASCII characters."
        )

    def redact(message: str) -> str:
        return message.replace(token, "[redacted]").replace(json.dumps(token)[1:-1], "[redacted]")

    try:
        url = loopback_url(args.url)
        with httpx2.Client(
            base_url=url,
            headers={"Authorization": f"Bearer {token}"},
            trust_env=False,
            follow_redirects=False,
            timeout=10,
        ) as client:
            if args.close:
                result = close_demo(client, customer_id)
            else:
                snapshots = build_snapshots(customer_id, stack_id, datetime.now(UTC))
                result = seed_demo(client, customer_id, stack_id, snapshots)
    except DemoError as error:
        raise SystemExit(redact(str(error))) from None
    except httpx2.RequestError:
        raise SystemExit("Registry request failed. Check the local server and --url.") from None
    except ValidationError as error:
        raise SystemExit(redact(f"Invalid demo data: {error}")) from None
    except (ValueError, KeyError, TypeError):
        raise SystemExit("The local registry returned an unexpected response.") from None
    print(redact(result))


if __name__ == "__main__":
    main()
