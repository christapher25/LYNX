"""APP-1 invariant: the api package computes nothing and calls nothing outbound. It imports none of the decision code (vanta, signals,
features, scripts, pipeline, models), no HTTP or socket client, and does no dynamic import. AST scan of every file under api/."""
import ast
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[2] / "api"
FORBIDDEN = {"vanta", "signals", "features", "scripts", "pipeline", "models", "gates", "data",
             "requests", "httpx", "urllib", "urllib3", "aiohttp", "socket", "http", "importlib", "subprocess"}


def api_files():
    return sorted(API.rglob("*.py"))


def imported_roots(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name.split(".")[0], node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                yield node.module.split(".")[0], node.lineno


def test_the_api_package_exists():
    assert (API / "__init__.py").exists() and api_files()


@pytest.mark.parametrize("path", api_files(), ids=lambda p: str(p.relative_to(API)))
def test_no_forbidden_import(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bad = [(m, ln) for m, ln in imported_roots(tree) if m in FORBIDDEN]
    assert not bad, f"{path.name} imports {bad}"


@pytest.mark.parametrize("path", api_files(), ids=lambda p: str(p.relative_to(API)))
def test_no_dynamic_import(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not {"__import__", "import_module", "exec", "eval"} & names, path.name


def test_the_scan_catches_a_forbidden_import():
    tree = ast.parse("from vanta import m3\nimport requests\nfrom .x import y\n")
    assert {m for m, _ in imported_roots(tree)} == {"vanta", "requests"}
