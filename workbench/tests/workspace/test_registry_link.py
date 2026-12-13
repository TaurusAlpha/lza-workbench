"""Contract checks for registry workspace metadata and local credentials."""

from pathlib import Path

import pytest
from pydantic import AnyHttpUrl, ValidationError

from lza_workbench.errors import LzaError
from lza_workbench.workspace.persistence import load_workspace_config, write_workspace_config
from lza_workbench.workspace.registry_credentials import load_registry_token
from lza_workbench.workspace.schema import RegistryLink, WorkspaceConfig


def test_optional_registry_link_round_trips(tmp_path: Path) -> None:
    config = WorkspaceConfig.create(customer_name="Test", customer_slug="test")
    assert config.registry is None
    config.registry = RegistryLink(
        url=AnyHttpUrl("http://localhost:8000"), customer_id="test", installation_id="installation-1",
    )
    write_workspace_config(tmp_path, config)
    assert load_workspace_config(tmp_path) == config


@pytest.mark.parametrize(
    "override",
    [
        {"url": "http://registry.example.test"},
        {"url": "https://user:private-token@registry.example.test"},
        {"url": "https://registry.example.test/?token=private-token"},
        {"customer_id": ""},
        {"installation_id": "../installation"},
        {"token": "private-token"},
    ],
)
def test_registry_link_rejects_invalid_values(override: dict[str, str]) -> None:
    registry = {"url": "https://registry.example.test", "customer_id": "c", "installation_id": "i"}
    with pytest.raises(ValidationError) as exc:
        WorkspaceConfig.model_validate({"customer": {"name": "Test", "slug": "test"}, "registry": registry | override})
    assert "private-token" not in str(exc.value)


def test_registry_token_precedence_and_redaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LZA_REGISTRY_TOKEN", "private-environment-token")
    path = tmp_path / ".config/lza-workbench/registry-token"
    path.parent.mkdir(parents=True)
    path.write_text("private-file-token\n", encoding="utf-8")
    path.chmod(0o644)
    workspace = tmp_path / "workspace"

    token = load_registry_token(workspace)
    assert token.get_secret_value() == "private-environment-token"
    assert "private-environment-token" not in repr(token)
    assert "private-environment-token" not in str(token)

    monkeypatch.delenv("LZA_REGISTRY_TOKEN")
    with pytest.raises(LzaError, match="0600") as exc:
        load_registry_token(workspace)
    assert "private-file-token" not in str(exc.value)
    path.chmod(0o600)
    token = load_registry_token(workspace)
    assert token.get_secret_value() == "private-file-token"
    assert "private-file-token" not in repr(token)
    path.unlink()
    with pytest.raises(LzaError, match="Set LZA_REGISTRY_TOKEN"):
        load_registry_token(workspace)
