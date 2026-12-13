"""Tests for package-level behavior and architectural import boundaries."""

from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
SOURCE_ROOT = PROJECT_ROOT / "src" / "lza_workbench"


def test_cli_main_returns_success() -> None:
    from lza_workbench.interfaces.cli import main

    assert main([]) == 0


def test_cli_version_option(capsys) -> None:
    from lza_workbench import __version__
    from lza_workbench.interfaces.cli import main

    assert main(["--version"]) == 0
    captured = capsys.readouterr()
    assert __version__ in captured.out


def test_domain_and_infrastructure_modules_do_not_import_cli_presentation_frameworks() -> None:
    """Keep domain, application, and infrastructure layers independent from Typer and Rich."""
    layer_directories = (
        "infrastructure/aws",
        "configuration",
        "installer",
        "workspace",
        "pipeline",
        "status",
    )
    forbidden_imports = {"rich", "typer"}
    violations: list[tuple[str, int, str]] = []

    for directory in layer_directories:
        for path in (SOURCE_ROOT / directory).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.split(".")[0] in forbidden_imports:
                            violations.append(
                                (str(path.relative_to(PROJECT_ROOT)), node.lineno, alias.name)
                            )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    if node.module.split(".")[0] in forbidden_imports:
                        violations.append(
                            (str(path.relative_to(PROJECT_ROOT)), node.lineno, node.module)
                        )

    assert not violations, (
        f"Domain/Infrastructure modules import presentation frameworks: {violations}"
    )


def test_lower_layers_do_not_import_higher_layers() -> None:
    """Keep interfaces out of feature and infrastructure modules."""
    domain_and_infra_dirs = ("infrastructure", "configuration", "installer", "workspace", "pipeline", "status")
    interface_package = "lza_workbench.interfaces"

    violations: list[tuple[str, int, str]] = []

    for directory in domain_and_infra_dirs:
        for path in (SOURCE_ROOT / directory).rglob("*.py"):
            package = ".".join(path.parent.relative_to(SOURCE_ROOT.parent).parts)
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    module = resolve_name("." * node.level + (node.module or ""), package)
                    names = [f"{module}.{alias.name}" for alias in node.names]
                else:
                    continue
                for name in names:
                    if name == interface_package or name.startswith(f"{interface_package}."):
                        violations.append((str(path.relative_to(PROJECT_ROOT)), node.lineno, name))

    assert not violations, f"Layering violations detected: {violations}"


def test_aws_adapters_do_not_import_workspace_or_features() -> None:
    """AWS adapters must remain thin boto3 wrappers without domain policy dependencies."""
    forbidden = {
        "lza_workbench.workspace",
        "lza_workbench.installer",
        "lza_workbench.config",
        "lza_workbench.configuration",
        "lza_workbench.pipeline",
        "lza_workbench.status",
        "lza_workbench.interfaces",
    }
    violations: list[tuple[str, int, str]] = []

    for path in (SOURCE_ROOT / "infrastructure" / "aws").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                for f in forbidden:
                    if node.module == f or node.module.startswith(f"{f}."):
                        violations.append(
                            (str(path.relative_to(PROJECT_ROOT)), node.lineno, node.module)
                        )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    for f in forbidden:
                        if alias.name == f or alias.name.startswith(f"{f}."):
                            violations.append(
                                (str(path.relative_to(PROJECT_ROOT)), node.lineno, alias.name)
                            )

    assert not violations, f"AWS layer imports domain/workspace packages: {violations}"


def _boto3_import_bindings(tree: ast.AST) -> dict[str, str]:
    bindings = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                package = alias.name.partition(".")[0]
                if package == "boto3":
                    bindings[alias.asname or package] = alias.name if alias.asname else package
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            if node.module.partition(".")[0] == "boto3":
                for alias in node.names:
                    bindings[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bindings


def test_no_direct_boto3_session_or_client_outside_factory() -> None:
    factory_path = SOURCE_ROOT / "infrastructure" / "aws" / "session.py"
    constructors = {"boto3.Session", "boto3.session.Session", "boto3.client", "boto3.resource"}
    forbidden_calls: list[tuple[str, int, str]] = []

    for path in sorted(SOURCE_ROOT.rglob("*.py")):
        if path == factory_path:
            continue

        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        bindings = _boto3_import_bindings(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            call = ast.unparse(node.func)
            root, separator, attributes = call.partition(".")
            qualified = f"{bindings.get(root, root)}{separator}{attributes}"
            if qualified in constructors or call == "session.client":
                forbidden_calls.append((str(path.relative_to(PROJECT_ROOT)), node.lineno, call))

    assert not forbidden_calls, f"Direct boto3 construction outside the factory: {forbidden_calls}"


def test_agent_does_not_import_other_interfaces_or_presentation_frameworks() -> None:
    forbidden = ("lza_workbench.interfaces.cli", "lza_workbench.interfaces.web", "typer", "rich", "fastapi")
    for path in (SOURCE_ROOT / "interfaces" / "agent").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
                names.extend(f"{node.module}.{alias.name}" for alias in node.names)
            else:
                continue
            assert not any(name == package or name.startswith(f"{package}.") for name in names for package in forbidden)
