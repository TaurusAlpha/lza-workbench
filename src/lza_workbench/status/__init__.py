"""Status and operational observation package."""

from importlib import import_module
from typing import Any

__all__ = [
    "ConfigurationRepoSummary",
    "InstallerStackSummary",
    "OverallHealthSummary",
    "PipelineSummary",
    "RootStatusResult",
    "derive_configuration_health",
    "derive_installer_health",
    "derive_overall_health",
    "derive_workspace_health",
    "get_root_status_workflow",
]


def __getattr__(name: str) -> Any:
    """Keep public status exports lazy so the publication schema can be imported independently."""
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    module = "health" if name.startswith("derive_") else "observer"
    return getattr(import_module(f"{__name__}.{module}"), name)
