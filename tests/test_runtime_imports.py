"""Runtime packages (kb/, schemas/) must not import db/ or ingest/: the Docker image ships only kb/ and schemas/."""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
RUNTIME = ("kb", "schemas")
FORBIDDEN = ("db", "ingest")


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = []
    for node in ast.walk(tree):  # walk: function-level (lazy) imports count too
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.append(node.module)
    return names


@pytest.mark.parametrize("path", sorted(p for pkg in RUNTIME for p in (ROOT / pkg).rglob("*.py")),
                         ids=lambda p: str(p.relative_to(ROOT)))
def test_runtime_module_does_not_import_dev_packages(path):
    bad = [n for n in _imports(path) if n.split(".")[0] in FORBIDDEN]
    assert not bad, f"{path.relative_to(ROOT)} imports {bad}; runtime code may only use kb/ and schemas/"
