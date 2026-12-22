"""No tracked .py file may read a global name that is never bound (no import, assignment, def, class or builtin).

TZ-1 removed `from datetime import date` from scripts/kg_build_edges.py, which still used `date`: the CLI crashed at start and no test noticed.
Standard library only (symtable). Not caught: a name that is bound somewhere in the module but not yet, or only on some branch, when it is read;
a module-level `x: int` with no value; a wrong attribute; names used only in annotations under `from __future__ import annotations` (never evaluated)."""
from __future__ import annotations

import ast
import builtins
import subprocess
import symtable
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ALWAYS = frozenset(dir(builtins)) | {"__file__", "__name__", "__doc__", "__spec__", "__package__", "__loader__", "__path__", "__cached__",
                                     "__builtins__", "__annotations__", "__module__", "__qualname__"}
# fixed by DEV-B's K2c; remove this entry and the xfail test below when it merges
KNOWN = {("scripts/kg_build_edges.py", "date")}


def _scopes(table):
    yield table
    for child in table.get_children():
        yield from _scopes(child)


def _module_walrus(node) -> set:
    """`:=` targets outside every function, lambda and class: in a module-level comprehension they bind a module name."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
        return set()
    own = {node.target.id} if isinstance(node, ast.NamedExpr) else set()
    return own.union(*(_module_walrus(c) for c in ast.iter_child_nodes(node)))


def findings(source: str, filename: str = "<source>") -> list[str]:
    """Names read as globals and never bound at module level, plus "*" for a star import (its names cannot be known, so the file is reported)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source, filename)
        top = symtable.symtable(source, filename, "exec")
    if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(tree)):
        return ["*"]
    scopes = list(_scopes(top))
    bound = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    bound |= _module_walrus(tree)
    # `global x` inside a function, then assigned (or imported, or def'd) there
    bound |= {s.get_name() for t in scopes[1:] for s in t.get_symbols()
              if s.is_declared_global() and (s.is_assigned() or s.is_imported() or s.is_namespace())}
    used = {s.get_name() for t in scopes for s in t.get_symbols() if s.is_referenced() and (t is top or s.is_global())}
    return sorted(used - bound - ALWAYS)


def tracked_py_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", "*.py"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p and (ROOT / p).is_file()]


def _scan(path: str) -> list[str]:
    return findings((ROOT / path).read_text(encoding="utf-8-sig"), path)


def test_no_tracked_python_file_reads_a_global_that_is_never_bound():
    files = tracked_py_files()
    assert len(files) > 100 and "scripts/kg_build_edges.py" in files            # the scan really saw the repository
    bad = [f"{p}: {name}" for p in files for name in _scan(p) if (p, name) not in KNOWN]
    assert not bad, "never bound ('*' = a star import, which hides what is bound):\n" + "\n".join(bad)


@pytest.mark.xfail(strict=True, reason="scripts/kg_build_edges.py uses `date` without importing it; fixed by K2c")
def test_the_known_crash_in_kg_build_edges_is_fixed():
    assert "date" not in _scan("scripts/kg_build_edges.py")


@pytest.mark.parametrize("source, name", [
    ("def f(a=date.today()): pass", "date"),                                    # only in a default argument
    ("def f():\n    return date.today()", "date"),                              # only inside a function
    ("class C:\n    x = date", "date"),
    ("class C:\n    def m(self):\n        return date", "date"),
    ("f = lambda: date", "date"),
    ("x = [date for _ in ()]", "date"),
    ("@date\ndef f(): pass", "date"),
    ("def f(a: date): pass", "date"),                                           # evaluated: no `from __future__ import annotations`
    ("def f():\n    global g\n    return g", "g"),
    ("def f():\n    date = 1\ndef h():\n    return date", "date"),              # another function's local does not count
    ("class C:\n    date = 1\n    def m(self):\n        return date", "date"),  # a class attribute does not count
])
def test_the_checker_catches_an_unbound_name(source, name):
    assert name in findings(source), source


@pytest.mark.parametrize("source", [
    "from datetime import date\ndef f(a=date.today()): return date",
    "import os.path\nos.sep",
    "def f():\n    return later()\ndef later(): pass",
    "def f():\n    global g\n    g = 1\ndef h(): return g",
    "def f():\n    x = 1\n    def h(): return x\n    return h",
    "try:\n    pass\nexcept Exception as e:\n    print(e)",
    "for i in range(3): pass\nprint(i)",
    "with open(__file__) as h: print(h, __name__)",
    "[y := 1 for _ in range(1)]\nprint(y)",
    "match 1:\n    case z: print(z)",
    "class C:\n    a = 1\n    b = a\n    def m(self): return __class__, super(), __module__",
    "from __future__ import annotations\ndef f(a: Missing) -> Other: pass",
])
def test_the_checker_accepts_bound_names(source):
    assert findings(source) == [], source


def test_a_star_import_is_reported_not_skipped():
    assert findings("from os import *\nprint(sep)") == ["*"]
