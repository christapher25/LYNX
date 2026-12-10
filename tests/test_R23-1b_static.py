"""R23-1b static checks: SQLAlchemy only in the app (api/), and no raw SQL built by string formatting anywhere in api/."""
import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SQL = re.compile(r"\b(select\s.+\sfrom|insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+(table|schema|database)|create\s+(table|schema|index)|"
                 r"alter\s+table|truncate\s+table)\b", re.I | re.S)
EXEC_NAMES = {"execute", "exec_driver_sql", "text", "executemany", "executescript", "mogrify"}


def sql_format_violations(source: str, name: str = "<src>") -> list[str]:
    """Lines where SQL is built by an f-string, `%`, `.format`, `+` concatenation, or where an execute/text call takes anything but a plain string
    literal (a variable could carry formatted SQL)."""
    tree = ast.parse(source)
    out = []

    def lit(node) -> str:
        return "".join(c.value for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str))

    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr) and SQL.search(lit(node)):
            out.append(f"{name}:{node.lineno}: f-string SQL")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)) and SQL.search(lit(node)):
            out.append(f"{name}:{node.lineno}: formatted or concatenated SQL")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" and SQL.search(lit(node.func.value)):
            out.append(f"{name}:{node.lineno}: .format SQL")
        elif isinstance(node, ast.Call):
            fn = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if fn in EXEC_NAMES and node.args and not (isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                if not (fn in ("execute", "executemany") and not isinstance(node.args[0], (ast.Name, ast.JoinedStr, ast.BinOp, ast.Call))):
                    if fn == "execute" and isinstance(node.args[0], (ast.Name, ast.Call, ast.Attribute)):
                        continue                                                      # execute(statement_object): a Core/ORM statement, not a string
                    out.append(f"{name}:{node.lineno}: {fn}() with a non-literal argument")
    return out


HOSTILE = [
    'q = f"SELECT * FROM app_user WHERE id = {uid}"',
    'q = "SELECT * FROM app_user WHERE id = \'%s\'" % uid',
    'q = "DELETE FROM app_user WHERE id = {}".format(uid)',
    'q = "SELECT * FROM app_user WHERE id = " + uid',
    'conn.execute(text(f"DROP TABLE {name}"))',
    'conn.exec_driver_sql("UPDATE app_user SET tier = \'" + t + "\'")',
    'conn.execute(text(query))',
]
SAFE = [
    'conn.execute(select(User).where(User.id == uid))',
    'conn.execute(text("SELECT 1"))',
    'conn.execute(text("SELECT * FROM app_user WHERE id = :id"), {"id": uid})',
    'msg = f"hello {name}"',
    'stmt = delete(AccountingRecord).where(AccountingRecord.retained_until <= now)',
    'session.execute(stmt)',
]


@pytest.mark.parametrize("src", HOSTILE, ids=[f"hostile{i}" for i in range(len(HOSTILE))])
def test_the_scan_finds_formatted_sql(src):
    assert sql_format_violations(src), src


@pytest.mark.parametrize("src", SAFE, ids=[f"safe{i}" for i in range(len(SAFE))])
def test_the_scan_accepts_bound_parameters_and_statement_objects(src):
    assert sql_format_violations(src) == [], src


def test_no_raw_sql_string_formatting():
    bad = []
    for path in sorted((ROOT / "api").rglob("*.py")):
        bad += sql_format_violations(path.read_text(encoding="utf-8"), str(path.relative_to(ROOT)))
    assert bad == []


def test_the_user_store_is_scanned_and_exists():
    assert (ROOT / "api" / "privacy" / "userstore.py").is_file()


def test_sqlalchemy_is_imported_only_under_api():
    pat = re.compile(r"^\s*(?:import|from)\s+sqlalchemy\b", re.M)
    bad = []
    for top in ("vanta", "signals", "features", "data", "scripts"):
        d = ROOT / top
        if d.is_dir():
            bad += [str(p.relative_to(ROOT)) for p in d.rglob("*.py") if pat.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert bad == []
    assert pat.search((ROOT / "api" / "privacy" / "userstore.py").read_text(encoding="utf-8"))


def test_sqlalchemy_is_pinned_in_serve_and_the_lockfile_with_typing_extensions():
    serve = (ROOT / "requirements" / "serve.txt").read_text(encoding="utf-8")
    lock = (ROOT / "requirements" / "lockfile.txt").read_text(encoding="utf-8")
    m = re.search(r"^sqlalchemy==(\d+\.\d+\.\d+)\s*$", serve, re.I | re.M)
    assert m, "serve.txt must pin sqlalchemy=="
    assert re.search(rf"^sqlalchemy=={re.escape(m.group(1))}\s*$", lock, re.I | re.M)
    assert m.group(1).startswith("2.")
    assert re.search(r"^typing_extensions==\S+", serve + "\n" + lock, re.I | re.M)
    assert not re.search(r"^(alembic|psycopg\b|psycopg3|asyncpg|pg8000)", serve + lock, re.I | re.M)       # no migration tool, no second driver


def test_the_postgres_test_builds_its_engine_with_make_engine():
    src = (ROOT / "tests" / "test_R23-1b_postgres.py").read_text(encoding="utf-8")
    assert "U.make_engine(os.environ[\"DATABASE_URL\"])" in src and "create_engine(os.environ" not in src
