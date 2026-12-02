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


def layers_imported(source: str, package: str) -> set[str]:
    """The `app.<layer>` packages a module imports. `package` is the module's own package (e.g.
    "app.services"), against which relative imports resolve. `from app import api` counts too."""
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            # level 1 is the module's own package, each further level one package up
            base = [package.rsplit(".", node.level - 1)[0]] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            # `from app import api` / `from .. import api`: the imported names are the layers
            names += [f"{module}.{a.name}" for a in node.names] if module == "app" else [module]
    return {n.split(".")[1] for n in names if n.startswith("app.")}


def _package(path: Path) -> str:
    return ".".join(("app", *path.relative_to(APP).parent.parts))


def test_every_package_has_a_rule():
    assert {p.relative_to(APP).parts[0] for p in MODULES} == set(MAY_IMPORT)


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.relative_to(APP).as_posix())
def test_imports_point_down(path):
    layer = path.relative_to(APP).parts[0]
    upward = layers_imported(path.read_text(encoding="utf-8"), _package(path)) - MAY_IMPORT[layer] - {layer}
    assert not upward, f"app/{layer} must not import app.{', app.'.join(sorted(upward))}"


@pytest.mark.parametrize(
    "source",
    [
        "from app.api.schemas import Health",
        "import app.api.schemas",
        "from app import api",
        "from ..api.schemas import Health",
        "from .. import api",
    ],
)
def test_an_upward_import_is_caught(source):
    assert layers_imported(source, "app.services") == {"api"}


def test_same_layer_and_third_party_imports_are_not_layers():
    source = (
        "from . import schemas\nfrom .review import ReviewService\nimport pydantic\nfrom app.db import tables"
    )
    assert layers_imported(source, "app.services") == {"services", "db"}
