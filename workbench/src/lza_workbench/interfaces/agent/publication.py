"""Collect and publish a registry snapshot from a verified local AWS context."""

from __future__ import annotations

import json

import httpx2
from pydantic import SecretStr, ValidationError

from lza_workbench.errors import LzaError
from lza_workbench.infrastructure.aws.session import resolve_aws_execution_context
from lza_workbench.status.observer import get_root_status_workflow
from lza_workbench.status.publication import project_publication_snapshot
from lza_workbench.workspace.context import load_workspace_context
from lza_workbench.workspace.registry_credentials import load_registry_token
from lza_workbench.workspace.target_verification import verify_customer_aws_context


class RegistryAuthenticationError(LzaError):
    pass


class RegistryInstallationNotFound(LzaError):
    pass


class RegistrySnapshotRejected(LzaError):
    pass


class RegistryUnavailable(LzaError):
    pass


class RegistryUnexpectedResponse(LzaError):
    pass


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


def _send_snapshot(url: str, snapshot_json: str, token: SecretStr) -> None:
    secret = token.get_secret_value()
    if not secret or not secret.isascii() or any(not char.isprintable() or char.isspace() for char in secret):
        raise RegistryAuthenticationError("Registry token is invalid. Check LZA_REGISTRY_TOKEN or the credential file.")
    try:
        with httpx2.Client(
            verify=True, follow_redirects=False, timeout=httpx2.Timeout(15.0, connect=5.0)
        ) as client:
            response = client.post(
                url,
                headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"},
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
        raise RegistryInstallationNotFound("Installation was not found. Register it in the registry first and verify registry.installation_id.")
    if code in {409, 422}:
        detail = _rejection_message(response, secret)
        raise RegistrySnapshotRejected(f"Registry rejected the snapshot (HTTP {code}). Check the registry link and snapshot. {detail}")
    if 500 <= code < 600:
        raise RegistryUnavailable(f"Registry is unavailable (HTTP {code}). Check the service and rerun.")
    raise RegistryUnexpectedResponse(f"Unexpected registry response (HTTP {code}). Check registry.url and the service endpoint.")


def publish_workspace_snapshot(*, dry_run: bool = False) -> str | None:
    workspace = load_workspace_context(include_state=False)
    link = workspace.config.registry
    if link is None:
        raise LzaError("Add registry.url, registry.customer_id, and registry.installation_id to lza-workspace.yaml.")

    target = workspace.environment_target
    aws = workspace.config.aws
    context = resolve_aws_execution_context(
        profile=aws.profile,
        region=aws.region,
        role_arn=aws.role_arn,
        prime_credentials=aws.prime_credentials,
    )
    verify_customer_aws_context(target=target, aws_context=context)
    status = get_root_status_workflow(environment_target=target, aws_context=context)
    try:
        snapshot = project_publication_snapshot(
            customer_id=link.customer_id,
            installation_id=link.installation_id,
            target=target,
            status=status,
        )
    except ValidationError:
        raise LzaError("Cannot publish the status snapshot. Check workspace metadata and the reported deployment status.") from None
    if dry_run:
        return snapshot.model_dump_json(indent=2)

    url = f"{str(link.url).rstrip('/')}/api/v1/installations/{link.installation_id}/snapshots"
    _send_snapshot(url, snapshot.model_dump_json(), load_registry_token(workspace.workspace_dir))
    return None
