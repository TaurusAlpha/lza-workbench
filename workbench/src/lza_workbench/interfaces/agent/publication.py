"""Collect and publish a registry snapshot from a verified local AWS context."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx2
from pydantic import SecretStr, ValidationError

from lza_workbench.errors import LzaError
from lza_workbench.infrastructure.aws.session import resolve_aws_execution_context
from lza_workbench.status.observer import get_root_status_workflow
from lza_workbench.status.publication import PublicationSnapshot, project_publication_snapshot
from lza_workbench.workspace.context import WorkspaceContext, load_workspace_context
from lza_workbench.workspace.registry_credentials import load_registry_token
from lza_workbench.workspace.target_verification import verify_customer_aws_context


class RegistryAuthenticationError(LzaError):
    pass


class RegistryCustomerNotFound(LzaError):
    pass


class RegistrySnapshotRejected(LzaError):
    pass


class RegistryUnavailable(LzaError):
    pass


class RegistryUnexpectedResponse(LzaError):
    pass


_CONFLICT_GUIDANCE = {
    "CUSTOMER_ID_CONFLICT": "The snapshot customer does not match the registry URL. Check registry.customer_id.",
    "TARGET_IDENTITY_CONFLICT": (
        "The workspace target differs from the registered customer. Check registry.customer_id, "
        "aws.account_id, aws.region, and the installer stack name."
    ),
    "STACK_ID_CONFLICT": (
        "The observed installer stack differs from the active generation binding. Verify the AWS "
        "target and customer registry record before publishing again."
    ),
    "CLOSED_GENERATION": (
        "This stack belongs to a closed generation. Verify the AWS target and ask the registry "
        "administrator to review the generation lifecycle if it is unexpected."
    ),
    "STALE_GENERATION_OBSERVATION": (
        "This collection overlaps a generation boundary. Run lza registry publish again to collect "
        "fresh observations after the boundary."
    ),
    "STALE_BINDING_OBSERVATION": (
        "A newer installer observation is already recorded. Run lza registry publish again to "
        "collect fresh live evidence."
    ),
    "NO_ACTIVE_GENERATION": (
        "There is no active generation and this snapshot has no eligible live installer stack "
        "observation. Verify AWS access and retry when the stack can be observed."
    ),
    "AMBIGUOUS_CLOCK": (
        "Workbench and registry clocks differ beyond the allowed skew. Synchronize the local "
        "system clock and publish again."
    ),
    "AMBIGUOUS_COLLECTION_TIME": (
        "Resource evidence predates collection beyond the allowed clock skew. Synchronize the "
        "local system clock and publish again."
    ),
}


def _rejection_message(response: httpx2.Response, token: str) -> str:
    try:
        body = response.json()
    except ValueError:
        body = response.text
    if isinstance(body, dict):
        body = body.get("message") or body.get("detail") or body
    message = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    message = message.replace(token, "[redacted]")
    return " ".join("".join(char for char in message if char.isprintable() or char.isspace()).split())[:500]


def _snapshot_conflict_message(detail: str) -> str:
    code, separator, explanation = detail.partition(": ")
    guidance = _CONFLICT_GUIDANCE.get(code)
    if guidance is None:
        return detail
    backend_detail = explanation if separator else detail
    return f"{guidance} Registry detail: {backend_detail}"


def _send_snapshot(url: str, snapshot_json: str, token: SecretStr, *, lease_token: str | None = None) -> None:
    secret = token.get_secret_value()
    if not secret or not secret.isascii() or any(not char.isprintable() or char.isspace() for char in secret):
        raise RegistryAuthenticationError("Registry token is invalid. Check LZA_REGISTRY_TOKEN or the credential file.")
    headers = {"Authorization": f"Bearer {secret}", "Content-Type": "application/json"}
    if lease_token is not None:
        headers["X-Worker-Lease"] = lease_token
    try:
        with httpx2.Client(
            verify=True, follow_redirects=False, timeout=httpx2.Timeout(15.0, connect=5.0)
        ) as client:
            response = client.post(
                url,
                headers=headers,
                content=snapshot_json,
            )
    except httpx2.RequestError:
        raise RegistryUnavailable("Registry is unavailable. Check the registry URL and connectivity, then rerun.") from None

    code = response.status_code
    if 200 <= code < 300:
        return
    if code in {401, 403}:
        raise RegistryAuthenticationError("Registry denied access. Check the administrator API token and its permissions.")
    if code == 404:
        raise RegistryCustomerNotFound(
            "Customer was not found. Register it in the registry first and verify registry.customer_id."
        )
    if code == 409:
        detail = _rejection_message(response, secret)
        guidance = _snapshot_conflict_message(detail)
        raise RegistrySnapshotRejected(
            f"Registry rejected the snapshot (HTTP 409). {guidance}"
        )
    if code == 422:
        detail = _rejection_message(response, secret)
        raise RegistrySnapshotRejected(
            f"Registry rejected the snapshot (HTTP 422). Check the v2 snapshot fields. {detail}"
        )
    if 500 <= code < 600:
        raise RegistryUnavailable(f"Registry is unavailable (HTTP {code}). Check the service and rerun.")
    raise RegistryUnexpectedResponse(f"Unexpected registry response (HTTP {code}). Check registry.url and the service endpoint.")


class AwsContextMismatch(LzaError):
    pass


def collect_snapshot(workspace: WorkspaceContext) -> PublicationSnapshot:
    link = workspace.config.registry
    if link is None:
        raise LzaError("Add registry.url and registry.customer_id to lza-workspace.yaml.")

    target = workspace.environment_target
    aws = workspace.config.aws
    context = resolve_aws_execution_context(
        profile=aws.profile,
        region=aws.region,
        role_arn=aws.role_arn,
        prime_credentials=aws.prime_credentials,
    )
    try:
        verify_customer_aws_context(target=target, aws_context=context)
    except LzaError as exc:
        raise AwsContextMismatch(str(exc)) from exc
    collection_started_at = datetime.now(UTC)
    status = get_root_status_workflow(environment_target=target, aws_context=context)
    try:
        return project_publication_snapshot(
            customer_id=link.customer_id,
            collection_started_at=collection_started_at,
            target=target,
            status=status,
        )
    except ValidationError:
        raise LzaError("Cannot publish the status snapshot. Check workspace metadata and the reported deployment status.") from None


def send_snapshot(workspace: WorkspaceContext, snapshot: PublicationSnapshot, token: SecretStr) -> None:
    link = workspace.config.registry
    assert link is not None
    url = f"{str(link.url).rstrip('/')}/api/v1/customers/{link.customer_id}/snapshots"
    _send_snapshot(url, snapshot.model_dump_json(), token)


def send_worker_snapshot(
    url: str, snapshot: PublicationSnapshot, token: SecretStr, lease_token: str
) -> None:
    _send_snapshot(url, snapshot.model_dump_json(), token, lease_token=lease_token)


def publish_workspace_snapshot(*, dry_run: bool = False) -> str | None:
    workspace = load_workspace_context(include_state=False)
    snapshot = collect_snapshot(workspace)
    if dry_run:
        return snapshot.model_dump_json(indent=2)
    send_snapshot(workspace, snapshot, load_registry_token(workspace.workspace_dir))
    return None
