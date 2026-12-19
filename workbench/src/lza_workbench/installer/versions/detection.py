"""Resolve the LZA version of a deployed installer stack."""

from __future__ import annotations

from typing import Any

from lza_workbench.infrastructure.aws.cloudformation import get_cloudformation_stack_template
from lza_workbench.infrastructure.aws.ssm import get_parameter_value
from lza_workbench.installer.templates import extract_template_version
from lza_workbench.installer.versions.constants import normalize_lza_version


def installer_version_parameter_name(accelerator_prefix: str, stack_name: str) -> str:
    prefix = accelerator_prefix.strip() or "AWSAccelerator"
    one_word_prefix = "accelerator" if prefix.lower() == "awsaccelerator" else prefix
    return f"/{one_word_prefix}/{stack_name.strip()}/version"


def resolve_deployed_installer_version(
    *,
    cfn_client: Any | None,
    ssm_client: Any | None,
    stack_name: str,
    accelerator_prefix: str,
) -> str | None:
    """Resolve a live installer version from SSM, then its stack template description."""
    version = _ssm_version(ssm_client, stack_name, accelerator_prefix)
    if version is not None:
        return version

    template_body = get_cloudformation_stack_template(client=cfn_client, stack_name=stack_name)
    if template_body is None:
        return None
    return extract_template_version(template_body)


def _ssm_version(client: Any, stack_name: str, prefix: str) -> str | None:
    value = get_parameter_value(
        name=installer_version_parameter_name(prefix, stack_name), client=client
    )
    return normalize_lza_version(value) if value is not None else None


def read_deployed_installer(
    *,
    cfn_client: Any,
    ssm_client: Any,
    stack_name: str,
    stack_id: str | None,
    accelerator_prefix: str,
) -> tuple[str | None, str | None]:
    """Read the installer template once and use it as the version fallback."""
    template = get_cloudformation_stack_template(
        client=cfn_client, stack_name=stack_id or stack_name
    )
    version = _ssm_version(ssm_client, stack_name, accelerator_prefix)
    if version is None and template is not None:
        version = extract_template_version(template)
    return template, version


__all__ = [
    "installer_version_parameter_name",
    "resolve_deployed_installer_version",
]
