"""The dependency rule (ADR 0001, ARCHITECTURE.md): imports point down the layers, never up."""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"

# The app packages each layer may import besides itself. `core` (settings, logging) sits beside
# everything and imports nothing; `app/main.py` is the composition root and may import anything.
MAY_IMPORT: dict[str, set[str]] = {
    "domain": set(),
    "core": set(),
    "db": {"domain", "core"},
    "llm": {"domain", "core"},
    "repositories": {"db", "domain", "core"},
    "services": {"repositories", "llm", "db", "domain", "core"},
    "workers": {"services", "repositories", "llm", "db", "domain", "core"},
    "api": {"services", "workers", "llm", "db", "domain", "core"},
}

MODULES = sorted(p for p in APP.rglob("*.py") if p.parent != APP)


def layers_imported(source: str) -> set[str]:
    """The `app.<layer>` packages a module's source imports."""
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.append(node.module)
    return {n.split(".")[1] for n in names if n.startswith("app.")}


def test_every_package_has_a_rule():
    assert {p.relative_to(APP).parts[0] for p in MODULES} == set(MAY_IMPORT)


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.relative_to(APP).as_posix())
def test_imports_point_down(path):
    layer = path.relative_to(APP).parts[0]
    upward = layers_imported(path.read_text(encoding="utf-8")) - MAY_IMPORT[layer] - {layer}
    assert not upward, f"app/{layer} must not import app.{', app.'.join(sorted(upward))}"


def test_an_upward_import_is_caught():
    source = "import app.db.tables\nfrom app.api.schemas import Health\nfrom pydantic import BaseModel\n"
    assert layers_imported(source) == {"db", "api"}
