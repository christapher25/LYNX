"""R23-2a: one scrubber (api/privacy/scrubber.py) that absorbs the R26 rules, is switched on for every loguru sink (API process and job children),
fails closed, and keeps its cut rules. Plus the carried residuals: a long quoted value at the tail edge, a URL scheme glued to a word, and a
token-hash path that git tracks."""
import importlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from loguru import logger

from api.privacy import scrubber as S
from scripts import run_data_refresh_daily as daily

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------------------------------------ the R26 rules, now in the one module
@pytest.mark.parametrize("line,secret", [
    ("connect redis://:pw12345x@h/0 failed", "pw12345x"),                                   # empty user
    ("connect postgresql://svc:Sup3rSecretPw@db.example/prod", "Sup3rSecretPw"),
    ("login bob:Secret99x@host ok", "Secret99x"),                                           # user:pw@host, no scheme
    ("at_postgresql://u:Sup3rPw@h/d", "Sup3rPw"),                                           # scheme glued to a word (R26 residual)
    ("x" * 40 + "://u:Sup3rPw@h/d", "Sup3rPw"),                                             # a scheme longer than 32 characters
    ("Authorization: Bearer Qk7ZxWm3PvRtYhNsLc6Jh1", "Qk7ZxWm3PvRtYhNsLc6Jh1"),
    ("Authorization: Basic dXNlcjpQazc/Wm39PXZ2abcd", "dXNlcjpQazc"),
    ("client_secret=ZzTop99xyz", "ZzTop99xyz"),
    ('{"db_password": "hunter2hunter2"}', "hunter2hunter2"),
    ("PGPASSWORD=Zq4Wm7Xv2Pk9 psql", "Zq4Wm7Xv2Pk9"),
    ("AWS_SECRET_ACCESS_KEY: Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"),
    ("GET /x?token=Zq4Wm7Xv2Pk9&a=1", "Zq4Wm7Xv2Pk9"),
    ("GET /x?a=1&apikey=Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"),
])
def test_every_r26_credential_shape_is_removed(line, secret):
    out = S.scrub(line)
    assert secret not in out and S.REDACTED in out, out


def test_the_url_scheme_and_a_plain_user_name_are_kept():
    assert S.scrub("redis://:pw12345x@h/0") == "redis://[REDACTED]@h/0"
    assert S.scrub("login bob:Secret99x@host ok") == "login bob:[REDACTED]@host ok"
    assert S.scrub("at_postgresql://u:Sup3rPw@h/d").startswith("at_postgresql://")


@pytest.mark.parametrize("line", ["basic checks passed", "the basic idea is fine", "bearer of bad news", "Basic auth is on"])
def test_bearer_and_basic_words_without_a_token_like_value_stay(line):
    assert S.scrub(line) == line


def test_a_nul_is_escaped_as_text_and_the_rest_is_still_scrubbed():
    out = S.scrub("a\x00b mail qzk7wmx9@example.com")
    assert "\x00" not in out and "a\\x00b" in out and "qzk7wmx9" not in out


def test_the_value_of_a_sensitive_environment_variable_is_removed(monkeypatch):
    monkeypatch.setenv("SOME_SECRET_VALUE", "abcdef123456")
    assert "abcdef123456" not in S.scrub("the value abcdef123456 appears")


def test_a_database_url_environment_value_loses_its_password_part(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://svc:Zq4Wm7Xv2Pk9@h/db")
    assert "Zq4Wm7Xv2Pk9" not in S.scrub("the login svc:Zq4Wm7Xv2Pk9 was refused")      # the user:password part of the URL value


def test_personal_data_rules_are_unchanged():
    out = S.scrub("mail qzk7wmx9@example.com phone +91 98765 43210 card 4111 1111 1111 1111")
    assert "qzk7wmx9" not in out and "98765" not in out and "4111" not in out


# ------------------------------------------------------------------------------------------------ fail closed
def test_a_fault_inside_the_scrub_returns_the_fixed_text_never_the_input(monkeypatch):
    monkeypatch.setattr(S, "_scrub", lambda t: (_ for _ in ()).throw(RuntimeError("boom")))
    secret = "password=Zq4Wm7Xv2Pk9"
    for fn in (S.scrub, S.scrub_exception):
        out = fn(secret)
        assert out == S.WITHHELD == "[line withheld: scrub failed]" and out != secret


def test_scrub_never_returns_its_input_unchanged_after_an_internal_exception(monkeypatch):
    class Boom:
        def sub(self, *a, **k):
            raise ValueError("x")
    monkeypatch.setattr(S, "_URL_CRED", Boom())
    text = "plain text with ://"
    assert S.scrub(text) != text and S.scrub(text) == S.WITHHELD


def test_a_fault_in_the_environment_pass_fails_closed(monkeypatch):
    class Boom:
        def search(self, *a):
            raise RuntimeError("x")
    monkeypatch.setattr(S, "_SENSITIVE_NAME", Boom())
    monkeypatch.setenv("SOME_SECRET_VALUE", "abcdef123456")
    assert S.scrub("value abcdef123456") == S.WITHHELD


def test_the_patcher_fails_closed_too(monkeypatch):
    monkeypatch.setattr(S, "_scrub", lambda t: (_ for _ in ()).throw(RuntimeError("boom")))
    record = {"message": "password=Zq4Wm7Xv2Pk9", "exception": None, "extra": {"a": "mail x@example.com"}}
    S._patch(record)
    assert record["message"] == S.WITHHELD and "example.com" not in str(record["extra"])


# ------------------------------------------------------------------------------------------------ 100k hostile timing (limit 50 ms)
HOSTILE = {
    "a*": "a" * 100_000, "a-": "a-" * 50_000, "a.": "a." * 50_000, "a:": "a:" * 50_000, "a@": "a@" * 50_000,
    "a/": "a/" * 50_000, "token*": "token" * 20_000, "w w": "w " * 50_000, "1*": "1" * 100_000, "1 1": "1 " * 50_000,
    "x+token:": "x" * 1000 + "token:" * 16_000, "bearer": "Bearer " + "A" * 99_000, "url": "://" + "a-" * 49_000,
    "url@": "x://" + "u" * 99_000, "password=": "password=" * 12_000, "email": "a" * 60_000 + "@" + "b" * 40_000,
    "quote": '"' * 100_000, "quote_run": 'password="' + "a b " * 24_000, "scheme": "a-" * 50_000 + "://",
    "qs": "?token=" * 14_000, "dashdash": "--password " * 10_000, "pem": "-----BEGIN PRIVATE KEY-----" * 4_000, "pem_body": "-----BEGIN PRIVATE KEY-----\n" + "A" * 99_000,
    "cookie": "Cookie:" * 14_000, "encoded": "password%3D" * 9_000, "auth": "Authorization: x " * 6_000, "curl": "-u a:" * 25_000, "flag": "--" * 50_000,
    "x-api-key": "x-api-key" * 11_000, "colon_tail": "a" * 50_000 + ":" * 50_000, "plus": "a+" * 50_000 + "://x",
}


@pytest.mark.parametrize("fn_name", ["scrub", "scrub_exception"])
def test_100k_hostile_inputs_scrub_in_under_50_ms(fn_name):
    fn = getattr(S, fn_name)
    worst = (0.0, "")
    for name, text in HOSTILE.items():
        t0 = time.perf_counter()
        out = fn(text)
        took = time.perf_counter() - t0
        worst = max(worst, (took, name))
        assert took < 0.05, (name, took)
        assert isinstance(out, str)
    print(f"worst {fn_name}: {worst[0] * 1000:.1f} ms ({worst[1]})")


# ------------------------------------------------------------------------------------------------ straddle sweep at every cut point
SWEEP = {
    "url_cred": ("connect postgresql://svcuser:", "Zq4Wm7Xv2Pk9@db.example/prod"),
    "empty_user": ("connect redis://:", "Zq4Wm7Xv2Pk9@h/0"),
    "bare_cred": ("login bob:", "Zq4Wm7Xv2Pk9@host"),
    "glued_scheme": ("at_postgresql://u:", "Zq4Wm7Xv2Pk9@h/d"),
    "named": ("client_secret=", "Zq4Wm7Xv2Pk9"),
    "json": ('{"db_password": "', 'Zq4Wm7Xv2Pk9"}'),
    "qs": ("GET /x?token=", "Zq4Wm7Xv2Pk9"),
    "bearer16": ("Authorization: Bearer ", "Qk7ZxWm3PvRtYhNsLc6Jh1"),
    "x_api_key": ("x-api-key: ", "Zq4Wm7Xv2Pk9"),
    "api_dash_key": ("api-key=", "Zq4Wm7Xv2Pk9"),
    "cookie": ("Cookie: sid=", "Zq4Wm7Xv2Pk9; other=1"),
    "set_cookie": ("Set-Cookie: session=", "Zq4Wm7Xv2Pk9; HttpOnly"),
    "passphrase": ("passphrase=", "Zq4Wm7Xv2Pk9"),
    "encoded": ("password%3D", "Zq4Wm7Xv2Pk9"),
    "cli_flag": ("run --password ", "Zq4Wm7Xv2Pk9"),
    "cli_token": ("run --token ", "Zq4Wm7Xv2Pk9"),
    "curl_u": ("curl -u admin:", "Zq4Wm7Xv2Pk9"),
    "auth_token": ("Authorization: Token ", "Zq4Wm7Xv2Pk9"),
    "auth_apikey": ("Authorization: ApiKey ", "Zq4Wm7Xv2Pk9"),
    "auth_digest": ("Authorization: Digest username=a, response=", "Zq4Wm7Xv2Pk9"),
    "pem": ("-----BEGIN RSA PRIVATE KEY-----\n", "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7Zq4Wm7Xv2Pk9\n-----END RSA PRIVATE KEY-----"),
}


def leaks(out, value):
    core = value.split("@")[0].strip('"}')
    return [core[i:i + 4] for i in range(len(core) - 3) if core[i:i + 4] in out]


def _sweep_text(case, o, where):
    kw, val = SWEEP[case]
    secret = kw + val
    if where == "cap":
        return " " * (S.SCRUB_MAX - o) + secret + " " * 200
    if where == "head":
        return " " * (S.EXC_HALF - o) + secret + " " * 6000
    return " " * 6000 + secret + " " * (S.EXC_HALF - len(secret) + o)


@pytest.mark.parametrize("where", ["cap", "head", "tail"])
@pytest.mark.parametrize("case", list(SWEEP))
def test_no_part_of_the_new_rules_secrets_leaks_at_any_cut_offset(case, where):
    kw, val = SWEEP[case]
    bad = {}
    for o in range(len(kw) + len(val) + 2):
        t = _sweep_text(case, o, where)
        out = S.scrub(t) if where == "cap" else S.scrub_exception(t)
        got = leaks(out, val)
        if got:
            bad[o] = got
    assert not bad, bad


# ------------------------------------------------------------------------------------------------ carried residual: a long quoted value at the tail edge
@pytest.mark.parametrize("quote", ['"', "'"])
def test_a_quoted_value_longer_than_300_characters_never_leaks_at_the_tail_edge(quote):
    words = " ".join(f"zq{i:04d}k" for i in range(400))                       # about 3,200 characters with spaces, every word distinct
    bad = []
    for shift in range(0, 3300, 53):                                          # the tail edge sweeps across the whole value
        text = " " * 6000 + f"password = {quote}{words}{quote} end" + " " * (S.EXC_HALF - 3300 - 20 + shift)
        out = S.scrub_exception(text)
        if "zq0" in out or "zq1" in out or "zq2" in out or "zq3" in out:
            bad.append(shift)
    assert not bad, bad


def test_a_long_quoted_value_with_no_closing_quote_in_the_window_is_not_a_leak_either():
    words = " ".join(f"zq{i:04d}k" for i in range(900))
    text = " " * 5000 + 'secret: "' + words + '"' + " tail line"
    out = S.scrub_exception(text)
    assert "zq0" not in out


# ------------------------------------------------------------------------------------------------ the daily scrub is a thin call
def test_the_daily_scrub_delegates_to_the_unified_scrubber(monkeypatch):
    monkeypatch.setattr(importlib.import_module("api.privacy.scrubber"), "scrub", lambda text: "UNIFIED:" + text)      # the module daily imports NOW (another test may have re-imported it)
    assert daily.scrub("hello").startswith("UNIFIED:")


def test_the_daily_scrub_still_stands_alone_when_the_import_fails(monkeypatch):
    monkeypatch.setitem(sys.modules, "api.privacy.scrubber", None)
    out = daily.scrub("postgresql://u:SecretPw1x@h/db and client_secret=ZzTop99xyz")
    assert "SecretPw1x" not in out and "ZzTop99xyz" not in out


# ------------------------------------------------------------------------------------------------ switched on for every sink
@pytest.fixture
def sinks():
    seen = {"a": [], "b": []}
    ids = [logger.add(lambda m: seen["a"].append(str(m)), format="{message}"), logger.add(lambda m: seen["b"].append(str(m)), format="{message}{exception}")]
    yield seen
    for i in ids:
        logger.remove(i)


def test_the_api_process_has_the_patcher_installed_and_installing_twice_is_a_no_op():
    api_main = importlib.import_module("api.main")
    S.uninstall()                                                                  # whatever an earlier test left: startup installs it
    api_main.create_app()
    assert logger._core.patcher is S._patch
    S.install()
    S.install()
    api_main.create_app()
    assert logger._core.patcher is S._patch


def test_every_sink_receives_scrubbed_text_including_a_sink_added_later(sinks):
    S.install()
    logger.info("mail qzk7wmx9@example.com and password=Zq4Wm7Xv2Pk9")
    later = []
    sid = logger.add(lambda m: later.append(str(m)), format="{message}")
    try:
        logger.info("again client_secret=ZzTop99xyz")
    finally:
        logger.remove(sid)
    blob = " ".join(sinks["a"] + sinks["b"] + later)
    assert "qzk7wmx9" not in blob and "Zq4Wm7Xv2Pk9" not in blob and "ZzTop99xyz" not in blob


def test_the_500_handler_exception_text_reaches_every_sink_scrubbed(sinks):
    from fastapi.testclient import TestClient
    import api.main as m
    app = m.create_app()

    @app.get("/boom-r23-2a")
    def boom():
        raise RuntimeError("db failed for qzk7wmx9@example.com with password=Zq4Wm7Xv2Pk9")
    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/boom-r23-2a")
    assert resp.status_code == 500 and "qzk7wmx9" not in resp.text
    blob = " ".join(sinks["a"] + sinks["b"])
    assert "RuntimeError" in blob and "qzk7wmx9" not in blob and "Zq4Wm7Xv2Pk9" not in blob


def test_a_job_child_started_by_the_runner_scrubs_its_log_output(tmp_path):
    from scripts import run_job
    script = tmp_path / "probe_job.py"
    script.write_text("from loguru import logger\nlogger.info('mail qzk7wmx9@example.com password=Zq4Wm7Xv2Pk9')\nprint('done')\n", encoding="utf-8")
    cmd = run_job.child_command({"script": str(script)}, [])
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=120, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert proc.returncode == 0 and "done" in proc.stdout
    assert "qzk7wmx9" not in proc.stderr + proc.stdout and "Zq4Wm7Xv2Pk9" not in proc.stderr + proc.stdout and "[REDACTED]" in proc.stderr


def test_the_runner_boots_a_module_job_with_its_arguments(tmp_path):
    from scripts import run_job
    pkg = tmp_path / "bootpkg_r23_2a"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "mod.py").write_text("import sys\nprint('ARGS', sys.argv[1:], __name__)\n", encoding="utf-8")
    cmd = run_job.child_command({"module": "bootpkg_r23_2a.mod"}, ["--x", "1"])
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=120, env=dict(os.environ, PYTHONPATH=str(tmp_path)))
    assert proc.returncode == 0 and "ARGS ['--x', '1'] __main__" in proc.stdout


def test_a_failing_job_keeps_its_exit_code_through_the_boot(tmp_path):
    from scripts import run_job
    script = tmp_path / "fail_job.py"
    script.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    proc = subprocess.run(run_job.child_command({"script": str(script)}, []), cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 3


# ------------------------------------------------------------------------------------------------ carried residual: a token-hash path that git tracks
def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=60)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    import config
    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    monkeypatch.setattr(config, "PROJECT_ROOT", root)
    return root


def test_a_token_hash_path_that_git_tracks_is_refused(repo, monkeypatch):
    import config
    f = repo / "data" / "x_token_hashes.json"
    f.write_text("{}", encoding="utf-8")
    assert _git(repo, "add", "-f", str(f)).returncode == 0
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(f))
    with pytest.raises(RuntimeError) as e:
        config.API_TOKEN_HASHES_PATH
    assert "API_TOKEN_HASHES_PATH" in str(e.value) and str(repo) not in str(e.value)


def test_an_untracked_covered_path_is_still_allowed(repo, monkeypatch):
    import config
    f = repo / "data" / "x_token_hashes.json"
    f.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(f))
    assert config.API_TOKEN_HASHES_PATH == f


def test_a_path_outside_the_repository_is_not_checked_against_git(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "_git_tracks", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not be asked")))
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(tmp_path / "outside_token_hashes.json"))
    assert config.API_TOKEN_HASHES_PATH == tmp_path / "outside_token_hashes.json"


def test_when_git_is_not_available_the_gitignore_rule_alone_applies(repo, monkeypatch):
    import config
    f = repo / "data" / "x_token_hashes.json"
    f.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("API_TOKEN_HASHES_PATH", str(f))
    monkeypatch.setattr(config.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("git")))
    assert config.API_TOKEN_HASHES_PATH == f


def test_a_token_equals_value_pair_is_now_scrubbed():                                  # was a KNOWN_GAP in R23-1a (not on the original list)
    assert "abcdef123456" not in S.scrub("token=abcdef123456")


@pytest.mark.parametrize("line,secret", [
    ("x-api-key: Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"), ("API-KEY: Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"), ("Cookie: a=1; sid=Zq4Wm7Xv2Pk9; b=2", "Zq4Wm7Xv2Pk9"),
    ("Set-Cookie: s=Zq4Wm7Xv2Pk9; Path=/", "Zq4Wm7Xv2Pk9"), ("passphrase=Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"), ("a?password%3DZq4Wm7Xv2Pk9&b=1", "Zq4Wm7Xv2Pk9"),
    ("a?token%3dZq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"), ("tool --password Zq4Wm7Xv2Pk9 --verbose", "Zq4Wm7Xv2Pk9"), ("tool --token Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"),
    ("tool --api-key 'Zq4 Wm7Xv2Pk9'", "Wm7Xv2Pk9"), ("curl -u admin:Zq4Wm7Xv2Pk9 http://h", "Zq4Wm7Xv2Pk9"), ("curl --user admin:Zq4Wm7Xv2Pk9 http://h", "Zq4Wm7Xv2Pk9"),
    ("Authorization: Token Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"), ("Authorization: ApiKey Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"),
    ("Authorization: Digest username=a, nonce=n, response=Zq4Wm7Xv2Pk9", "Zq4Wm7Xv2Pk9"), ('{"authorization": "Token Zq4Wm7Xv2Pk9", "x": 1}', "Zq4Wm7Xv2Pk9"),
    ("-----BEGIN PRIVATE KEY-----\nZq4Wm7Xv2Pk9MIIE\n-----END PRIVATE KEY-----", "Zq4Wm7Xv2Pk9"),
    ("key -----BEGIN OPENSSH PRIVATE KEY-----Zq4Wm7Xv2Pk9 and no end", "Zq4Wm7Xv2Pk9"),
])
def test_round_3_secret_shapes_are_removed(line, secret):
    assert secret not in S.scrub(line) and secret not in S.scrub_exception(line)


@pytest.mark.parametrize("line", ["tool -u alice", "curl -u alice http://h", "tool --verbose --token", "tool --tokens-file x.txt", "no cookie today", "cookie policy: updated",
                                  "the passphrase prompt", "api key rotated", "-----BEGIN CERTIFICATE-----\nMIIC\n-----END CERTIFICATE-----"])
def test_ordinary_text_near_the_new_rules_is_kept(line):
    assert S.scrub(line) == line


def test_after_a_pem_block_the_rest_of_the_message_is_kept():
    out = S.scrub("before -----BEGIN PRIVATE KEY-----\nZq4Wm7Xv2Pk9\n-----END PRIVATE KEY----- after")
    assert out.startswith("before ") and out.endswith(" after") and "Zq4Wm7Xv2Pk9" not in out


def test_a_pem_block_that_began_before_the_tail_window_never_leaks_its_body():
    body = "\n".join("QUJD" + f"{i:04d}" + "Zq4Wm7Xv2Pk9Zq4Wm7Xv2Pk9Zq4Wm7Xv2Pk9Zq4Wm7Xv2Pk9" for i in range(400))      # about 25,000 characters: longer than the rule's own bound, so only the tail-window rule covers the part that is left
    bad = []
    for shift in range(0, 4600, 61):                                                  # text after the END line: the tail window starts in the body, at the END line, or after it
        text = "x " * 3000 + "-----BEGIN PRIVATE KEY-----\n" + body + "\n-----END PRIVATE KEY-----" + " tail " * (shift // 6)
        if "Zq4Wm7Xv2Pk9" in S.scrub_exception(text):
            bad.append(shift)
    assert not bad, bad
