"""TZ-1 invariant: no LYNX code reads the laptop's local clock. The laptop runs in US Central; "today" and every stamp is IST (data/ist_clock.py).
AST based, no allowlist: an entry needs LEAD's agreement."""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = ["data", "scripts", "features", "vanta", "prism", "signals", "kg", "pitstore"]
# time.localtime() / time.ctime() etc. read the local clock when the timestamp argument is left out; the number is how many positional args make them explicit
TIME_FUNCS = {"localtime": 1, "ctime": 1, "asctime": 1, "strftime": 2}


def _dotted(node) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    parts.append(node.id if isinstance(node, ast.Name) else "?")
    return ".".join(reversed(parts))


def _zoned(call: ast.Call, position: int) -> bool:
    """A zone is given: tz=..., or the positional argument at `position`, and it is not the literal None."""
    given = [k.value for k in call.keywords if k.arg in ("tz", "tzinfo")] + list(call.args[position:position + 1])
    return any(not (isinstance(v, ast.Constant) and v.value is None) for v in given)


def local_clock_reads(source: str) -> list[tuple[int, str]]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func)
        owner, _, func = name.rpartition(".")
        owner = owner.rpartition(".")[2].lstrip("_")
        bad = (
            (owner == "date" and func == "today")
            or (owner == "datetime" and func in ("today", "utcnow"))
            or (owner == "datetime" and func == "now" and not _zoned(node, 0))
            or (owner == "datetime" and func in ("fromtimestamp",) and not _zoned(node, 1))
            or (owner == "Timestamp" and func in ("now", "today") and not _zoned(node, 0))
            or (owner == "Timestamp" and func == "utcnow")
            or (owner == "time" and func in TIME_FUNCS and len(node.args) < TIME_FUNCS[func])
        )
        if bad:
            found.append((node.lineno, name))
    return found


@pytest.mark.parametrize("source", [
    "date.today()", "datetime.date.today()", "datetime.now()", "datetime.datetime.now()", "datetime.now(tz=None)", "datetime.today()", "datetime.utcnow()",
    "time.localtime()", "time.strftime('%Y')", "pd.Timestamp.now()", "pd.Timestamp.today()", "pd.Timestamp.utcnow()", "datetime.fromtimestamp(0)",
    "_dt.date.today()", "time.ctime()",
])
def test_the_checker_catches_each_local_read(source):
    assert local_clock_reads(source), source


@pytest.mark.parametrize("source", [
    "datetime.now(IST)", "datetime.now(timezone.utc)", "datetime.now(tz=IST)", "pd.Timestamp.now(IST)", "pd.Timestamp.now(tz='Asia/Kolkata')",
    "datetime.fromtimestamp(t, IST)", "time.strftime('%Y', time.gmtime())", "time.monotonic()", "time.time()", "today_ist()", "now_ist()",
])
def test_the_checker_leaves_zoned_and_monotonic_reads_alone(source):
    assert not local_clock_reads(source), source


def test_no_lynx_module_reads_the_local_clock():
    offenders = []
    for package in PACKAGES:
        for path in sorted((ROOT / package).rglob("*.py")):
            offenders += [f"{path.relative_to(ROOT).as_posix()}:{line} {what}" for line, what in local_clock_reads(path.read_text(encoding="utf-8-sig"))]
    assert offenders == []
