"""pyilevia stays extractable: no Home Assistant, no reaching into the integration.

ruff (TID251/TID252, pyilevia/ruff.toml) enforces the same at lint time; this
test also guards runs where only pytest is used.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pyilevia

PACKAGE = Path(pyilevia.__file__).parent
FORBIDDEN = ("homeassistant", "custom_components")


def _imports(path: Path) -> list[tuple[str, int]]:
    """(module, relative level) of every import in a source file."""
    found: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.extend((alias.name, 0) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append((node.module or "", node.level))
    return found


def test_sources_found():
    assert {path.name for path in PACKAGE.glob("*.py")} >= {"client.py", "models.py"}


def test_no_forbidden_imports():
    offenders = [
        (path.name, module)
        for path in PACKAGE.glob("*.py")
        for module, level in _imports(path)
        if level == 0 and module.split(".")[0] in FORBIDDEN
    ]
    assert offenders == []


def test_relative_imports_stay_inside_the_package():
    offenders = [(path.name, module) for path in PACKAGE.glob("*.py") for module, level in _imports(path) if level > 1]
    assert offenders == []


def test_only_runtime_dependency_is_aiohttp():
    third_party = {
        module.split(".")[0]
        for path in PACKAGE.glob("*.py")
        for module, level in _imports(path)
        if level == 0 and module.split(".")[0] not in {"__future__", *__import__("sys").stdlib_module_names}
    }
    assert third_party == {"aiohttp"}
