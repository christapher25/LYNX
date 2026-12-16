"""L1 invariants: the LLM stays out of every decision path, and the harness never reaches the labels."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_PARTS = ("vanta", "signals", "api")


def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in {"import_module", "__import__"}:
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    yield arg.value


def test_no_llm_in_decision_path():
    offenders = []
    for part in FORBIDDEN_PARTS:
        for f in (ROOT / part).rglob("*.py"):
            for name in _imports(f):
                if name == "llm" or name.startswith("llm."):
                    offenders.append(f"{f.relative_to(ROOT)} imports {name}")
    assert not offenders, offenders


def test_the_llm_package_does_not_import_the_decision_path():
    offenders = []
    for f in (ROOT / "llm").glob("*.py"):
        for name in _imports(f):
            if name.split(".")[0] in {"vanta", "signals", "models", "features"}:
                offenders.append(f"{f.name} imports {name}")
    assert not offenders, offenders
