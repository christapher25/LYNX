"""R23-2a TESTER: key-store stamp (size + content digest), several handles, reader meeting a replace; run_job bootstrap; scrubber shapes;
git-verdict cache. Temp folders only; fakes only."""
import hashlib
import json
import os
import threading
import time
import uuid
from pathlib import Path

import pytest

from api.privacy import crypto

MASTER = crypto.generate_master_key()


def uid():
    return str(uuid.uuid4())


@pytest.fixture
def ks(tmp_path):
    p = tmp_path / "keys" / "ks.json"
    crypto.Vault.create(p, MASTER)
    return p


def h(p):
    return crypto.Vault.open(p, MASTER)


def pin_mtime(p, ns=1_700_000_000_000_000_000):
    os.utime(p, ns=(ns, ns))


# ------------------------------------------------------------------ stamp
def test_stamp_is_size_and_blake2b_of_the_content(ks):
    raw = ks.read_bytes()
    assert crypto._stamp(ks) == (len(raw), hashlib.blake2b(raw, digest_size=16).digest())
    assert crypto._stamp(ks.with_name("nope.json")) is None


def test_open_and_reload_stamp_come_from_the_same_read_as_the_document(ks, monkeypatch):
    """A writer replaces the file between a stamp read and a doc read in the OLD design. Now one read serves both: feed two different
    contents on successive reads and the stamp must equal the digest of the document actually loaded."""
    a = h(ks)
    a.new_key_version()
    new_raw = ks.read_bytes()
    old_raw = new_raw.replace(b'"highest": 2', b'"highest": 1') if b'"highest": 2' in new_raw else new_raw
    reads = []
    real = Path.read_bytes

    def flip(self):
        if self == ks:
            reads.append(1)
            return real(self) if len(reads) == 1 else old_raw
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", flip)
    doc, stamp = crypto._read_doc_stamped(ks)
    assert stamp == crypto._digest(real(ks)) and len(reads) == 1


def test_save_stamps_the_payload_it_wrote_and_a_second_handle_agrees(ks):
    a, b = h(ks), h(ks)
    a.new_key_version()
    assert a._stamp == crypto._stamp(ks)
    assert b._stamp != a._stamp
    b._refresh_if_changed()
    assert b._stamp == a._stamp and b.active_key_id == a.active_key_id


def test_a_same_size_same_mtime_rotate_then_retire_is_followed_by_every_stale_handle(ks):
    a, b, c = h(ks), h(ks), h(ks)
    v = a.encrypt("email", "x@example.com")
    k2 = a.new_key_version()
    pin_mtime(ks)
    assert b.encrypt("email", "y@example.com").split(".")[1] == k2          # b followed the rotate
    a.retire("k1", [])
    size_after = ks.stat().st_size
    pin_mtime(ks)
    # c still holds k1 as active (opened before the rotate): it must move to k2 now, whatever the mtime and size say
    assert c.active_key_id == "k1"
    assert c.encrypt("email", "z@example.com").split(".")[1] == k2
    assert c.active_key_id == k2 and size_after == ks.stat().st_size


def test_three_handles_alternate_rotate_and_retire_and_every_encrypt_uses_the_key_on_disk(ks):
    hs = [h(ks) for _ in range(3)]
    live = []
    for i in range(12):
        actor = hs[i % 3]
        new = actor.new_key_version()
        pin_mtime(ks)
        for other in hs:
            kid = other.encrypt("email", f"u{i}@example.com").split(".")[1]
            on_disk = json.loads(ks.read_text(encoding="utf-8"))["active"]
            assert kid == on_disk == new, (i, kid, on_disk)
        live.append(new)
        old = [k for k in hs[(i + 1) % 3].key_ids() if k != new]
        for k in old:
            hs[(i + 2) % 3].retire(k, [])
            pin_mtime(ks)
    assert json.loads(ks.read_text(encoding="utf-8"))["active"] == live[-1]


def test_concurrent_handles_creating_user_keys_lose_none(ks):
    users = [uid() for _ in range(12)]
    errs = []

    def run(u):
        try:
            h(ks).create_user_key(u)
        except Exception as e:                                           # noqa: BLE001
            errs.append(repr(e))
    ts = [threading.Thread(target=run, args=(u,)) for u in users]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert not errs, errs
    assert sorted(h(ks).user_ids()) == sorted(users)


def test_concurrent_rotate_gives_unique_ids_and_the_counter_never_goes_back(ks):
    got = []

    def run():
        got.append(h(ks).new_key_version())
    ts = [threading.Thread(target=run) for _ in range(8)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert sorted(got, key=lambda k: int(k[1:])) == [f"k{i}" for i in range(2, 10)]
    doc = json.loads(ks.read_text(encoding="utf-8"))
    assert doc["highest"] == 9 and doc["active"] == "k9" and set(doc["keys"]) == {"k1"} | set(got)


def test_concurrent_create_and_delete_of_different_users_keep_each_others_work(ks):
    keep = [uid() for _ in range(5)]
    gone = [uid() for _ in range(5)]
    for u in gone:
        h(ks).create_user_key(u)
    errs = []

    def mk(u):
        try:
            h(ks).create_user_key(u)
        except Exception as e:                                           # noqa: BLE001
            errs.append(repr(e))

    def rm(u):
        try:
            assert h(ks).delete_user_key(u) is True
        except Exception as e:                                           # noqa: BLE001
            errs.append(repr(e))
    ts = [threading.Thread(target=mk, args=(u,)) for u in keep] + [threading.Thread(target=rm, args=(u,)) for u in gone]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert not errs, errs
    assert sorted(h(ks).user_ids()) == sorted(keep)


def test_a_reader_meeting_a_replace_gets_a_none_stamp_and_then_a_good_reload(ks, monkeypatch):
    a = h(ks)
    other = h(ks)
    other.new_key_version()
    real = Path.read_bytes
    fails = {"n": 3}

    def flaky(self):
        if self == ks and fails["n"] > 0:
            fails["n"] -= 1
            raise PermissionError("replace in progress")
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", flaky)
    assert crypto._stamp(ks) is None                                    # a refused stamp read is None, not an exception
    fails["n"] = 3
    assert a.encrypt("email", "q@example.com").split(".")[1] == "k2"      # stamp None != old -> reload retries the refused reads
    assert a._stamp == crypto._digest(real(ks))


def test_a_permanently_unreadable_store_fails_closed_never_encrypts_under_the_cached_key(ks, monkeypatch):
    a = h(ks)

    def never(self):
        if self == ks:
            raise PermissionError("locked")
        return Path.read_bytes.__wrapped__(self) if hasattr(Path.read_bytes, "__wrapped__") else b""
    monkeypatch.setattr(crypto.time, "sleep", lambda s: None)
    monkeypatch.setattr(Path, "read_bytes", never)
    with pytest.raises(crypto.KeyCustodyError):
        a.encrypt("email", "x@example.com")


def test_a_deleted_key_store_raises_and_does_not_encrypt(ks):
    a = h(ks)
    ks.unlink()
    with pytest.raises((FileNotFoundError, crypto.KeyCustodyError)):
        a.encrypt("email", "x@example.com")


def test_a_replaced_with_garbage_store_raises_and_keeps_nothing_half_loaded(ks, monkeypatch):
    a = h(ks)
    good = ks.read_bytes()
    ks.write_bytes(b"{not json")
    monkeypatch.setattr(crypto.time, "sleep", lambda s: None)
    with pytest.raises(crypto.KeyCustodyError):
        a.encrypt("email", "x@example.com")
    ks.write_bytes(good)
    assert a.encrypt("email", "x@example.com").startswith("v1.k1.")


def test_whitespace_only_change_is_a_new_stamp_and_reloads_harmlessly(ks):
    a = h(ks)
    ks.write_bytes(ks.read_bytes() + b"\n")
    assert crypto._stamp(ks) != a._stamp
    assert a.encrypt("email", "x@example.com").startswith("v1.k1.") and a._stamp == crypto._stamp(ks)


def test_the_stamp_read_cost_stays_small_for_thousands_of_users(ks):
    a = h(ks)
    for _ in range(300):
        a.create_user_key(uid())
    size = ks.stat().st_size
    t0 = time.perf_counter()
    for _ in range(200):
        crypto._stamp(ks)
    per = (time.perf_counter() - t0) / 200
    assert per < 0.01, (size, per)                                       # 300 users: well under 10 ms per encrypt call


# ------------------------------------------------------------------ KNOWN GAP (carried): a user key shredded by another process
def test_encrypt_for_refuses_a_user_key_another_handle_already_deleted(ks):      # FIXED in R23-2a round 3 (was a KNOWN_GAP)
    api, purge = h(ks), h(ks)
    u = uid()
    api.create_user_key(u)
    assert api.encrypt_for(u, "email", "a@example.com")                  # the API handle caches the key
    assert purge.delete_user_key(u) is True
    on_disk = json.loads(ks.read_text(encoding="utf-8"))
    assert u not in on_disk.get("users", {})
    with pytest.raises(crypto.KeyCustodyError):
        api.encrypt_for(u, "email", "b@example.com")


# ================================================================== run_job bootstrap
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import run_job                                              # noqa: E402


def _run(job, args, env=None):
    cmd = run_job.child_command(job, args)
    return subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


@pytest.fixture
def job_script(tmp_path):
    s = tmp_path / "j.py"
    s.write_text(
        "import sys, os\nfrom loguru import logger\nlogger.remove(); logger.add(sys.stdout, format='{message}')\n"
        "print('ARGV', sys.argv[1:], __name__, os.path.basename(__file__))\n"
        "logger.info('password=Zq9xKd82LmPw hello')\n"
        "m = sys.argv[1] if len(sys.argv) > 1 else ''\n"
        "if m == 'exit3': sys.exit(3)\n"
        "if m == 'raise': raise ValueError('boom')\n", encoding="utf-8")
    return s


def test_script_job_runs_as_main_with_its_argv_and_logs_are_scrubbed(job_script):
    r = _run({"script": str(job_script)}, ["a b", "--x=1"])
    assert r.returncode == 0 and "ARGV ['a b', '--x=1'] __main__ j.py" in r.stdout
    assert "password=[REDACTED] hello" in r.stdout and "Zq9xKd82LmPw" not in r.stdout


@pytest.mark.parametrize("args,code", [(["exit3"], 3), (["raise"], 1), ([], 0)])
def test_the_exit_code_is_the_jobs_own(job_script, args, code):
    assert _run({"script": str(job_script)}, args).returncode == code


def test_module_job_keeps_its_program_name_and_argument_errors_exit_2():
    r = _run({"module": "json.tool"}, ["--help"])
    assert r.returncode == 0 and r.stdout.startswith("usage: python -m json.tool")
    assert _run({"module": "json.tool"}, ["--bogus"]).returncode == 2


def test_a_missing_module_or_script_fails_with_exit_1_not_a_hang():
    assert _run({"module": "no.such.module_x"}, []).returncode == 1
    assert _run({"script": "scripts/does_not_exist_x.py"}, []).returncode == 1


def test_the_scrubber_status_file_says_installed_and_an_unwritable_status_path_does_not_stop_the_job(tmp_path):
    f = tmp_path / "s.txt"
    r = _run({"module": "json.tool"}, ["--help"], env=dict(os.environ, LYNX_JOB_SCRUBBER_STATUS=str(f)))
    assert r.returncode == 0 and f.read_text() == "installed"
    r = _run({"module": "json.tool"}, ["--help"], env=dict(os.environ, LYNX_JOB_SCRUBBER_STATUS=str(tmp_path / "no" / "dir" / "s")))
    assert r.returncode == 0


def test_a_scrubber_import_failure_still_runs_the_job_and_says_so(tmp_path):
    (tmp_path / "sitecustomize.py").write_text(
        "import sys\nclass B:\n    def find_spec(self, n, p=None, t=None):\n        if n == 'api.privacy.scrubber': raise ImportError('blocked')\nsys.meta_path.insert(0, B())\n")
    f = tmp_path / "s.txt"
    r = _run({"module": "json.tool"}, ["--help"], env=dict(os.environ, PYTHONPATH=str(tmp_path), LYNX_JOB_SCRUBBER_STATUS=str(f)))
    assert r.returncode == 0 and f.read_text() == "NOT installed: ImportError" and "without it" in r.stderr


class _Proc:
    def __init__(self, done):
        self.done = done

    def poll(self):
        return 0 if self.done else None


def test_await_status_reads_the_report_and_gives_unknown_when_the_job_ends_without_one(tmp_path):
    f = tmp_path / "s"
    assert run_job._await_scrubber_status(_Proc(True), f, 1).startswith("unknown")
    f.write_text("", encoding="utf-8")
    assert run_job._await_scrubber_status(_Proc(True), f, 1).startswith("unknown")        # an empty (half-written) file is not a report
    f.write_text("NOT installed: X", encoding="utf-8")
    assert run_job._await_scrubber_status(_Proc(False), f, 1) == "NOT installed: X"
    f.unlink()
    t0 = time.monotonic()
    assert run_job._await_scrubber_status(_Proc(False), f, 0.3).startswith("unknown") and time.monotonic() - t0 < 2


def test_status_line_shows_not_installed_and_unknown_but_is_silent_when_installed():
    base = {"name": "j", "state": "running", "run_id": "1"}
    assert "log scrubber NOT installed: ImportError" in run_job.one_line({**base, "scrubber": "NOT installed: ImportError"})
    assert "log scrubber unknown" in run_job.one_line({**base, "scrubber": "unknown (no report from the job's bootstrap)"})
    assert "scrubber" not in run_job.one_line({**base, "scrubber": "installed"}) and "scrubber" not in run_job.one_line(base)


def test_an_uncaught_exception_and_sys_exit_text_no_longer_reach_the_job_error_log_unscrubbed(job_script):      # FIXED in round 3
    """The patcher covers loguru sinks. Python's own traceback printer and sys.exit('text') write to stderr directly."""
    job_script.write_text("import sys\nif len(sys.argv) > 1 and sys.argv[1] == 'x': sys.exit('failed password=Zq9xKd82LmPw')\n"
                          "raise ValueError('https://u:Zq9xKd82LmPw@h/x')\n", encoding="utf-8")
    first, second = _run({"script": str(job_script)}, []), _run({"script": str(job_script)}, ["x"])
    assert "Zq9xKd82LmPw" not in first.stderr and "ValueError" in first.stderr
    assert "Zq9xKd82LmPw" not in second.stderr and second.returncode == 1


# ================================================================== the git verdict cache
import config                                               # noqa: E402


def _git(repo, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, env=env, check=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    _git(r, "config", "commit.gpgsign", "false")
    config._GIT_VERDICTS.clear()
    yield r
    config._GIT_VERDICTS.clear()


def test_git_tracks_true_for_committed_and_staged_false_for_untracked_and_removed(repo):
    for name in ("a.json", "sp ace.json", "ü.json", "-x.json"):
        (repo / name).write_text("{}")
    assert not any(config._git_tracks_uncached(repo / n, repo) for n in ("a.json", "sp ace.json", "ü.json", "-x.json"))
    _git(repo, "add", "a.json", "sp ace.json", "ü.json", "--", "-x.json")
    assert all(config._git_tracks_uncached(repo / n, repo) for n in ("a.json", "sp ace.json", "ü.json", "-x.json"))        # staged counts; "-x" is no option
    _git(repo, "commit", "-q", "-m", "x", "--no-verify")
    assert config._git_tracks_uncached(repo / "a.json", repo)
    _git(repo, "rm", "-q", "--cached", "a.json")
    assert not config._git_tracks_uncached(repo / "a.json", repo)


def test_git_tracks_false_for_outside_nonrepo_and_missing_git(tmp_path, repo, monkeypatch):
    other = tmp_path / "x.json"
    other.write_text("{}")
    assert config._git_tracks_uncached(other, repo) is False                       # outside the repo: ValueError path
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "f").write_text("")
    assert config._git_tracks_uncached(plain / "f", plain) is False                # not a repository
    monkeypatch.setattr(config.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("git")))
    assert config._git_tracks_uncached(repo / "a.json", repo) is False
    monkeypatch.setattr(config.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("git", 10)))
    assert config._git_tracks_uncached(repo / "a.json", repo) is False


def test_the_verdict_is_cached_per_root_and_path_including_a_failing_git(repo, monkeypatch):
    (repo / "a.json").write_text("{}")
    (repo / "b.json").write_text("{}")
    calls = []
    real = config.subprocess.run

    def spy(*a, **k):
        calls.append(a[0][-1])
        return real(*a, **k)
    monkeypatch.setattr(config.subprocess, "run", spy)
    for _ in range(50):
        config._git_tracks(repo / "a.json", repo)
    assert calls == ["a.json"]
    config._git_tracks(repo / "b.json", repo)
    assert calls == ["a.json", "b.json"]
    monkeypatch.setattr(config.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    assert config._git_tracks(repo / "c.json", repo) is False
    monkeypatch.setattr(config.subprocess, "run", real)
    (repo / "c.json").write_text("{}")
    _git(repo, "add", "c.json")
    assert config._git_tracks(repo / "c.json", repo) is False                      # the cached failure sticks for the process (pinned: INFO)


def test_a_file_tracked_after_the_first_read_is_noticed_only_after_a_restart(repo):
    (repo / "t.json").write_text("{}")
    assert config._git_tracks(repo / "t.json", repo) is False
    _git(repo, "add", "t.json")
    assert config._git_tracks(repo / "t.json", repo) is False
    config._GIT_VERDICTS.clear()
    assert config._git_tracks(repo / "t.json", repo) is True


# ================================================================== scrubber: shapes the unified rules must catch, and known gaps
from api.privacy.scrubber import scrub, scrub_exception, REDACTED        # noqa: E402

SEC = "Zq9xKd82LmPw"


@pytest.mark.parametrize("line", [
    f"postgresql://user:{SEC}@db.host:5432/x", f"redis://:{SEC}@h:6379/0", f"at_postgresql://u:{SEC}@h", f"mongodb+srv://u:{SEC}@c.net/db",
    f"jdbc:postgresql://h/db?user=a&password={SEC}", f"https://h/p?token={SEC}&x=1", f"Authorization: Bearer {SEC}{SEC}", f"Authorization: Basic {SEC}{SEC}",
    f"password={SEC}", f'"password": "{SEC}"', f"'password': '{SEC}'", f"PGPASSWORD={SEC}", f"client_secret = {SEC}", f"password = '{SEC} with space'",
    f'{{"api_key":"{SEC}"}}', f"DB_PASSWORD:{SEC}", f"ftp://u:{SEC}@h/", f"user:{SEC}@host", f"secret: {SEC}", f"token: {SEC}", f"secret_key = {SEC}",
    f"AWS_SECRET_ACCESS_KEY={SEC}EXAMPLE", f"dsn=postgresql://bob:{SEC}@h/db", f"amqp://guest:{SEC}@h//", f"smtp://a%40b.com:{SEC}@h",
    f"headers={{'Authorization': 'Bearer {SEC}{SEC}'}}", f"DATABASE_URL=postgresql+psycopg2://bob:{SEC}@db/lynx", f'url="postgresql://bob:{SEC}@h/db"'])
def test_shapes_that_are_scrubbed_by_scrub_and_scrub_exception(line):
    assert SEC not in scrub(line) and SEC not in scrub_exception(line)


@pytest.mark.parametrize("line", [
    "basic checks passed", "the token bucket is full", "bearer of bad news", "reset password link sent", "no password set", "tokenizer ready",
    "monkey=banana", "author=bob", "keyboard", "compass=north", "2026-12-10 20:40:11 INFO job started pid 4242", "C:/x/file.py:12 error",
    "http://example.com/a/b?c=d", "ping 10.0.0.1:8080 ok", "time 12:30:45@host", "see https://docs.example.com/guide", "passed=5 failed=0"])
def test_ordinary_lines_are_untouched(line):
    assert scrub(line) == line


@pytest.mark.parametrize("line,expected", [
    ("token_count=12", "token_count=[REDACTED]"), ("tokens: 1200", "tokens: [REDACTED]"), ("n=3, secrets_found=0", "n=3, secrets_found=[REDACTED]"),
    ("password_changed_at=2026-01-01", "password_changed_at=[REDACTED]"), ("key=value pair", "key=[REDACTED] pair")])
def test_KNOWN_over_redaction_of_counters_and_names_that_contain_a_secret_word(line, expected):
    assert scrub(line) == expected


@pytest.mark.parametrize("line", [
    f"x-api-key: {SEC}", f"api-key={SEC}", f"Cookie: sid={SEC}", f"set-cookie: session={SEC}; HttpOnly", f"passphrase={SEC}", f"Authorization: Token {SEC}{SEC}",
    f"Authorization: ApiKey {SEC}{SEC}", f"--password {SEC}", f"curl -u admin:{SEC} http://h", f"password%3D{SEC}",
    f"-----BEGIN PRIVATE KEY-----\n{SEC}MIIEvQ\n-----END PRIVATE KEY-----", f"headers={{'x-api-key': '{SEC}'}}"])
def test_shapes_that_leaked_before_round_3_are_now_scrubbed(line):              # FIXED in round 3 (were KNOWN_GAP)
    assert SEC not in scrub(line) and SEC not in scrub_exception(line)


@pytest.mark.parametrize("line", [
    f"mysql -u root -p{SEC} db", f"//u:{SEC}@h", f'password="a \\" {SEC}"', f"password='it''s {SEC}'"])
def test_KNOWN_GAP_pinned_residual_shapes_that_still_leak(line):                  # LEAD: -pX is too costly a false positive; escaped quotes stay pinned
    assert SEC in scrub(line)


def test_a_digest_authorization_header_is_redacted_to_the_end_of_the_line():
    assert SEC not in scrub(f"authorization=Digest username=a response={SEC}")


# ================================================================== round 3
import importlib.util as _ilu
from loguru import logger as _logger
from api.privacy import scrubber as _S


def _second_copy():
    spec = _ilu.spec_from_file_location("scrubber_copy_x", Path(_S.__file__))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def clean_patcher():
    saved = _logger._core.patcher
    _logger._core.patcher = None
    yield
    _logger._core.patcher = saved


def test_a_second_copy_of_the_module_is_treated_as_ours_and_a_foreign_patcher_is_refused(clean_patcher):
    copy = _second_copy()
    copy.install()
    assert _logger._core.patcher is copy._patch and _logger._core.patcher is not _S._patch
    _S.install()                                                              # the original module accepts the copy's patcher and takes over
    assert _logger._core.patcher is _S._patch
    _S.uninstall()
    assert _logger._core.patcher is None
    copy.install()
    _S.uninstall()                                                            # uninstall also removes a copy's patcher
    assert _logger._core.patcher is None
    foreign = lambda record: None
    _logger._core.patcher = foreign
    with pytest.raises(RuntimeError, match="already configured"):
        _S.install()
    _S.uninstall()
    assert _logger._core.patcher is foreign                                   # a foreign patcher is neither replaced nor removed


def test_the_marker_is_only_on_the_scrubbers_own_patcher():
    assert getattr(_S._patch, "_lynx_scrubber", False) is True and not hasattr(_S._patch_record, "_lynx_scrubber")


def test_user_key_checks_the_stamp_so_a_shredded_key_is_no_longer_used(ks):
    api, purge = h(ks), h(ks)
    u = uid()
    api.create_user_key(u)
    assert api.encrypt_for(u, "email", "a@example.com")
    purge.delete_user_key(u)
    with pytest.raises(crypto.KeyCustodyError):
        api.encrypt_for(u, "email", "b@example.com")
    assert api.has_user_key(u) is False
    old = h(ks)
    purge.create_user_key(u)
    assert old.has_user_key(u) is True                                         # and a key created elsewhere is seen at once


def test_user_key_reads_stay_cheap_when_nothing_changed(ks, monkeypatch):
    a = h(ks)
    u = uid()
    a.create_user_key(u)
    reloads = []
    real = a._reload
    monkeypatch.setattr(a, "_reload", lambda: (reloads.append(1), real())[1])
    for _ in range(20):
        a.encrypt_for(u, "email", "a@example.com")
    assert reloads == []                                                        # the stamp matched: no reload, no re-parse


# ---------------------------------------------------------------- hooks: exit codes unchanged, text scrubbed
HOOK_CASES = {
    "none": "import sys; sys.exit(None)", "zero": "import sys; sys.exit(0)", "three": "import sys; sys.exit(3)", "big": "import sys; sys.exit(255)",
    "neg": "import sys; sys.exit(-1)", "true": "import sys; sys.exit(True)", "empty": "import sys; sys.exit('')", "float": "import sys; sys.exit(3.5)",
    "str": f"import sys; sys.exit('bad password={SEC if False else 'Zq9xKd82LmPw'}')", "raise": "raise ValueError('https://u:Zq9xKd82LmPw@h/x')",
    "chained": "try:\n    raise KeyError('password=Zq9xKd82LmPw')\nexcept KeyError as e:\n    raise RuntimeError('wrapped') from e",
    "thread": "import threading\nt = threading.Thread(target=lambda: (_ for _ in ()).throw(ValueError('token=Zq9xKd82LmPw')))\nt.start(); t.join()",
    "kbint": "raise KeyboardInterrupt", "syntax": "x = (  # password=Zq9xKd82LmPw",
}


@pytest.mark.parametrize("name", sorted(HOOK_CASES))
def test_with_the_bootstrap_the_exit_code_is_the_same_as_a_plain_run_and_no_secret_reaches_stderr(tmp_path, name):
    f = tmp_path / f"{name}.py"
    f.write_text(HOOK_CASES[name] + "\n", encoding="utf-8")
    plain = subprocess.run([sys.executable, str(f)], cwd=str(REPO), capture_output=True, text=True, errors="replace")
    boot = _run({"script": str(f)}, [])
    assert boot.returncode == plain.returncode, (plain.returncode, boot.returncode)
    assert "Zq9xKd82LmPw" not in boot.stderr
    if name in ("str", "raise", "chained", "thread"):
        assert "Zq9xKd82LmPw" in plain.stderr                                   # the test would be empty if a plain run did not show it


def test_the_traceback_stays_useful_after_scrubbing(tmp_path):
    f = tmp_path / "t.py"
    f.write_text("def inner():\n    raise ValueError('password=Zq9xKd82LmPw and more')\ndef outer():\n    inner()\nouter()\n", encoding="utf-8")
    err = _run({"script": str(f)}, []).stderr
    assert "Traceback" in err and "inner" in err and "outer" in err and "ValueError" in err and "password=[REDACTED]" in err


def test_KNOWN_GAP_other_stderr_writers_are_not_scrubbed(tmp_path):
    f = tmp_path / "w.py"
    f.write_text("import sys, warnings\nprint('password=Zq9xKd82LmPw', file=sys.stderr)\nwarnings.warn('token=Zq9xKd82LmPw')\n"
                 "class A:\n    def __del__(self): raise ValueError('secret=Zq9xKd82LmPw')\nA()\n", encoding="utf-8")
    assert _run({"script": str(f)}, []).stderr.count("Zq9xKd82LmPw") >= 3


def test_KNOWN_GAP_sys_exit_with_an_exception_object_or_a_tuple_is_printed_by_python(tmp_path):
    f = tmp_path / "e.py"
    f.write_text("import sys\nsys.exit(ValueError('password=Zq9xKd82LmPw'))\n", encoding="utf-8")
    assert "Zq9xKd82LmPw" in _run({"script": str(f)}, []).stderr


# ---------------------------------------------------------------- the round-3 shapes
S3 = "Zq9xKd82LmPw"


@pytest.mark.parametrize("line", [
    f"x-api-key: {S3}", f"api-key={S3}", f"X-Api-Key: {S3}", f"apikey: {S3}", f"Cookie: sid={S3}; other=1", f"Set-Cookie: session={S3}; HttpOnly; Secure",
    f"cookie : {S3}", f"passphrase={S3}", f"PASSPHRASE: {S3}", f"password%3D{S3}", f"token%3d{S3}", f"secret%3D{S3}", f"--password {S3}", f"--token {S3}",
    f"--db-password {S3}", f"--api-key {S3}", f"--apikey {S3}", f"--client-secret '{S3} x'", f'--password "{S3} y"', f"--password={S3}", f"--token={S3}",
    f"curl -u admin:{S3} http://h", f"curl --user admin:{S3} http://h", f"curl -u 'admin:{S3}' h", f"Authorization: Token {S3}{S3}", f"Authorization: ApiKey {S3}",
    f'Authorization: Digest username="a", response="{S3}"', f"authorization: {S3}", f"Authorization=Negotiate {S3}", f"headers={{'Authorization': 'Token {S3}'}}",
    f'"Authorization": "Bearer {S3}{S3}"', f"-----BEGIN PRIVATE KEY-----\n{S3}\n-----END PRIVATE KEY-----", f"-----BEGIN RSA PRIVATE KEY-----{S3}",
    f"-----BEGIN EC PRIVATE KEY-----\n{S3}\n-----END EC PRIVATE KEY-----", f"-----BEGIN ENCRYPTED PRIVATE KEY-----\n{S3}\n-----END ENCRYPTED PRIVATE KEY-----",
    f'{{"k": "-----BEGIN PRIVATE KEY-----\\n{S3}\\n-----END PRIVATE KEY-----\\n"}}'])
def test_round_3_shapes_are_scrubbed_in_both_scrubs(line):
    assert S3 not in scrub(line) and S3 not in scrub_exception(line)


@pytest.mark.parametrize("line", [
    "--tokens-file /tmp/t", "--token-count 5", "--password-file /tmp/p", "--secret-key-file k.pem", "--passphrase-file x", "ls -u", "psql -U bob -d db", "ssh -u x",
    "grep -u pattern file", "the cookie jar is empty", "cookie policy updated", "Cookies: 0 stored", "the authorization step passed", "authorization levels: 3",
    "authorized users: 12", "my api key rotated", "api key id=3", "monkey --patch", "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----",
    "-----BEGIN PUBLIC KEY-----\nMIIB\n-----END PUBLIC KEY-----", "curl -s http://h", "curl -u", "token bucket", "passphrase policy", "please enter your passphrase",
    "ratio=0.5", "user:alice logged in"])
def test_round_3_rules_leave_ordinary_text_alone(line):
    assert scrub(line) == line


@pytest.mark.parametrize("line,expected", [
    ("--token-file=/tmp/t", "--token-file=[REDACTED]"), ("apikey_rotation_days=90", "apikey_rotation_days=[REDACTED]"), ("sort -u a:b", "sort -u [REDACTED]"),
    ("du -u x:y", "du -u [REDACTED]")])
def test_KNOWN_over_redaction_of_round_3_rules(line, expected):
    assert scrub(line) == expected


def test_KNOWN_GAP_a_pgp_private_key_block_and_an_aws_signature_still_leak():
    assert S3 in scrub(f"-----BEGIN PGP PRIVATE KEY BLOCK-----\n{S3}\n-----END PGP PRIVATE KEY BLOCK-----")
    assert S3 in scrub(f"Authorization: AWS4-HMAC-SHA256 Credential=AKIA/x, Signature={S3}")


def test_KNOWN_GAP_a_private_key_body_longer_than_the_scrub_bound_is_not_matched():
    key = "-----BEGIN PRIVATE KEY-----\n" + ("MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7" + S3 + "\n") * 160
    assert len(key) > 8000 and S3 in scrub(key + "-----END PRIVATE KEY-----")


@pytest.mark.parametrize("offset", [0, 3700, 3990, 4000, 4010, 4300, 7000, 7700, 7990, 8000, 8010, 8300])
def test_a_private_key_anywhere_near_the_cut_points_never_leaks(offset):
    key = "-----BEGIN PRIVATE KEY-----\n" + "\n".join(["MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7" + S3] * 20) + "\n-----END PRIVATE KEY-----"
    text = "a " * (offset // 2) + key + " tail " + "z " * 5000
    assert S3 not in scrub(text) and S3 not in scrub_exception(text)


@pytest.mark.parametrize("pad", [3000, 4100, 6000])
def test_a_private_key_that_begins_before_the_tail_window_of_a_long_exception_never_leaks(pad):
    key = "-----BEGIN PRIVATE KEY-----\n" + "\n".join(["MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7" + S3] * 60) + "\n-----END PRIVATE KEY-----"
    text = "x " * pad + key + " end"
    assert S3 not in scrub_exception(text) and S3 not in scrub(text)


def test_the_new_regexes_stay_fast_on_hostile_100k_inputs():
    shapes = ["-----BEGIN PRIVATE KEY-----" * 4000, "authorization: " * 7000, "cookie:" * 14000, "--password " * 9000, "-u a:" * 20000, "-----BEGIN " * 9000,
              "Authorization: a " * 6000, "set-cookie: " * 8000, "--" + "a-" * 50000 + "token ", "-u " + "a" * 100000 + ":", "authorization=" + "a " * 50000]
    worst = 0.0
    for s in shapes:
        t0 = time.perf_counter()
        scrub(s)
        scrub_exception(s)
        worst = max(worst, time.perf_counter() - t0)
    assert worst < 0.25, worst


@pytest.mark.parametrize("lines,pad", [(92, 3000), (130, 2500), (110, 4000), (120, 100)])
def test_a_private_key_whose_body_runs_through_the_start_of_the_tail_window_never_leaks(lines, pad):
    """The exception tail window starts about 4,300 characters before the end: here it opens INSIDE the key body (BEGIN is out of view)."""
    key = "-----BEGIN PRIVATE KEY-----\n" + "\n".join(["MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7" + S3] * lines) + "\n-----END PRIVATE KEY-----"
    text = "x " * pad + key + " end"
    assert len(text) > 8000 and S3 not in scrub_exception(text)
