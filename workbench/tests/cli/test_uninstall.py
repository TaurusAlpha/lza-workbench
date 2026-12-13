"""CLI contract checks for the uninstall management-account guard."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from lza_workbench.infrastructure.aws.session import AwsClientFactory
from lza_workbench.interfaces.cli import main
from lza_workbench.workspace.persistence import load_workspace_config, write_workspace_config


@pytest.mark.parametrize("mode", ["--dry-run", "--force"])
def test_cli_uninstall_rejects_wrong_management_account(
    mode: str,
    initialized_workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = load_workspace_config(initialized_workspace)
    config.aws.account_id = "111111111111"
    write_workspace_config(initialized_workspace, config)

    with (
        patch.object(AwsClientFactory, "validate_identity", return_value={"account": "222222222222"}),
        patch.object(AwsClientFactory, "get_client") as get_client,
    ):
        result = main(["uninstall", "--workspace-dir", str(initialized_workspace), mode])

    assert result == 1
    output = capsys.readouterr().out
    assert "Expected account 111111111111, STS account 222222222222" in " ".join(output.split())
    assert "aws.profile" in output
    get_client.assert_not_called()
