"""Contract checks for registry workspace metadata."""

from pathlib import Path

import pytest
from pydantic import AnyHttpUrl, ValidationError

from lza_workbench.workspace.persistence import load_workspace_config, write_workspace_config
from lza_workbench.workspace.schema import RegistryLink, WorkspaceConfig


def test_optional_registry_link_round_trips(tmp_path: Path) -> None:
    config = WorkspaceConfig.create(customer_name="Test", customer_slug="test")
    assert config.registry is None
    config.registry = RegistryLink(
        url=AnyHttpUrl("http://localhost:8000"), customer_id="test"
    )
    write_workspace_config(tmp_path, config)
    assert load_workspace_config(tmp_path) == config


@pytest.mark.parametrize(
    "override",
    [
        {"url": "ftp://registry.example.test"},
        {"url": "https://user:private-token@registry.example.test"},
        {"url": "https://registry.example.test/?token=private-token"},
        {"customer_id": ""},
        {"customer_id": "Upper_Case"},
        {"token": "private-token"},
        {"unexpected": "value"},
    ],
)
def test_registry_link_rejects_invalid_values(override: dict[str, str]) -> None:
    registry = {"url": "https://registry.example.test", "customer_id": "c"}
    with pytest.raises(ValidationError) as exc:
        WorkspaceConfig.model_validate({"customer": {"name": "Test", "slug": "test"}, "registry": registry | override})
    assert "private-token" not in str(exc.value)
