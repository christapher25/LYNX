"""F17: writes to the real data folders are refused under pytest and nothing is installed otherwise. Every refusal is tried on a stand-in
data folder in a child process; for the real folders only the pure question write_guard.is_guarded() is asked. Nothing here writes real data."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import config
import write_guard

ROOT = Path(__file__).resolve().parents[1]


def child(code: str, *args, test_name: str | None = "stand_in::test", pytest_args: list | None = None):
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    env["PYTHONPATH"] = str(ROOT)
    if test_name:
        env["PYTEST_CURRENT_TEST"] = test_name
    cmd = [sys.executable, "-B", *(pytest_args or ["-c", textwrap.dedent(code)]), *map(str, args)]
    return subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


def ok(result) -> str:
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def stand_in(tmp_path) -> Path:
    data = tmp_path / "data"
    for folder in ("raw/_manifests", "processed/features"):
        (data / folder).mkdir(parents=True)
    (data / "raw" / "_manifests" / "a.json").write_text("old", encoding="utf-8")
    (data / "code.py").write_text("x = 1", encoding="utf-8")
    return data


# the modules the Windows tasks start; forward_decide_scheduled comes with DECIDE-SCHED and is taken as soon as it is there
SCHEDULED = ("scripts.run_data_refresh", "scripts.run_data_refresh_daily", "scripts.run_forward_log", "scripts.forward_decide_scheduled")
NOTHING = "print('pytest' in sys.modules, 'write_guard' in sys.modules, 'config' in sys.modules)"


def test_a_normal_run_of_the_scheduled_modules_installs_nothing():
    out = ok(child(f"""
        import importlib, importlib.util, sys
        for name in {SCHEDULED!r}:
            if name != "scripts.forward_decide_scheduled" or importlib.util.find_spec(name):
                importlib.import_module(name)
        {NOTHING}
    """, test_name=None))
    assert out.split()[-3:] == ["False", "False", "True"]


def test_the_daily_command_itself_installs_nothing():
    """`python -m scripts.run_data_refresh_daily --help` as the task starts it, without PYTEST_CURRENT_TEST."""
    out = ok(child(f"""
        import runpy, sys
        sys.argv = ["run_data_refresh_daily", "--help"]
        try:
            runpy.run_module("scripts.run_data_refresh_daily", run_name="__main__", alter_sys=True)
        except SystemExit as exc:
            assert not exc.code, exc.code
        {NOTHING}
    """, test_name=None))
    assert "--final-attempt" in out and out.split()[-3:] == ["False", "False", "True"]


def test_under_pytest_the_real_folders_are_guarded_and_the_code_is_not():
    for folder in (config.RAW_DATA_DIR, config.PROCESSED_DATA_DIR, config.CONSTITUENTS_DIR, config.MANIFEST_DIR, config.BHAVCOPY_DIR):
        assert write_guard.is_guarded(folder / "x.json"), folder
        assert write_guard.is_guarded(os.path.join(os.path.realpath(folder), "x.json")), folder      # reached without the link
    assert not write_guard.is_guarded(config.DATA_ROOT / "incremental.py")
    assert not write_guard.is_guarded(config.LOG_DIR / "x.log")


def test_a_child_without_conftest_and_without_pytest_is_guarded():
    out = ok(child("""
        import sys, config, write_guard
        print('pytest' in sys.modules, write_guard.is_guarded(config.MANIFEST_DIR / 'x.json'))
    """))
    assert out.split() == ["False", "True"]


def test_a_test_that_moves_data_root_writes_there_and_still_not_to_the_real_one(tmp_path):
    out = ok(child("""
        import sys
        from pathlib import Path
        import config, write_guard
        real = config.MANIFEST_DIR
        config.DATA_ROOT = Path(sys.argv[1])
        (config.DATA_ROOT / 'raw').mkdir(parents=True)
        (config.DATA_ROOT / 'raw' / 'x.json').write_text('new')
        print(write_guard.is_guarded(real / 'x.json'), write_guard.is_guarded(config.DATA_ROOT / 'raw' / 'x.json'))
    """, tmp_path / "moved"))
    assert out.split() == ["True", "False"]


def test_every_kind_of_change_is_refused_and_reading_is_not(tmp_path):
    data = stand_in(tmp_path)
    (tmp_path / "outside.txt").write_text("o", encoding="utf-8")
    out = ok(child("""
        import os, shutil, sys
        from pathlib import Path
        import write_guard
        data, outside = Path(sys.argv[1]), Path(sys.argv[2])
        write_guard.install(data)
        raw, old = data / 'raw', data / 'raw' / '_manifests' / 'a.json'
        tries = {
            'write': lambda: old.write_text('new'),
            'append': lambda: open(old, 'a'),
            'os.open': lambda: os.open(raw / 'n', os.O_CREAT | os.O_WRONLY),
            'update in place': lambda: open(old, 'r+'),
            'write only, no create': lambda: os.open(old, os.O_WRONLY),
            'replace into': lambda: os.replace(outside, old),
            'rename out': lambda: os.rename(old, outside.with_name('taken')),
            'remove': lambda: os.remove(old),
            'rmdir': lambda: os.rmdir(data / 'processed' / 'features'),
            'rmtree': lambda: shutil.rmtree(data / 'processed'),
            'mkdir': lambda: (raw / 'new_folder').mkdir(),
            'copy': lambda: shutil.copyfile(outside, raw / 'copied'),
        }
        for name, attempt in tries.items():
            try:
                attempt()
                print('WRITTEN', name)
            except write_guard.RealDataWrite as e:
                assert 'stand_in::test' in str(e) and str(data.name) in str(e), str(e)
                print('refused', name)
        assert old.read_text() == 'old'
        (raw / '_manifests').mkdir(parents=True, exist_ok=True)      # existing: nothing is written
        (data / 'code.py').write_text('x = 2')                       # not a data folder
        outside.write_text('free')
        print('end')
    """, data, tmp_path / "outside.txt"))
    assert "WRITTEN" not in out and out.count("refused") == 12 and out.strip().endswith("end")
    assert (data / "raw" / "_manifests" / "a.json").read_text(encoding="utf-8") == "old"


def test_a_worktree_link_is_followed(tmp_path):
    main = stand_in(tmp_path)
    tree = tmp_path / "tree" / "data"
    (tree / "raw").mkdir(parents=True)
    ok(child("""
        import os, sys
        from pathlib import Path
        main, tree = Path(sys.argv[1]), Path(sys.argv[2])

        def link(target, name):
            if os.name == 'nt':
                import _winapi
                _winapi.CreateJunction(str(target), str(name))
            else:
                os.symlink(target, name, target_is_directory=True)

        link(main / 'processed', tree / 'processed')
        link(main / 'raw' / '_manifests', tree / 'raw' / '_manifests')
        import write_guard
        write_guard.install(tree)
        for path in (tree / 'processed' / 'x', tree / 'raw' / '_manifests' / 'x', main / 'processed' / 'x', main / 'raw' / '_manifests' / 'x',
                     main / 'raw' / 'new_at_top'):
            try:
                path.write_text('new')
                raise SystemExit(f'written: {path}')
            except write_guard.RealDataWrite:
                pass
    """, main, tree))


def test_a_link_out_of_the_data_and_an_alias_into_it_are_both_refused(tmp_path):
    """A data folder kept somewhere else through a link (a second disk), and another link that leads back into the data."""
    data = stand_in(tmp_path)
    store = tmp_path / "other_disk" / "store"
    store.mkdir(parents=True)
    ok(child("""
        import os, sys
        from pathlib import Path
        data, store, alias = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])

        def link(target, name):
            if os.name == 'nt':
                import _winapi
                _winapi.CreateJunction(str(target), str(name))
            else:
                os.symlink(target, name, target_is_directory=True)

        link(store, data / 'raw' / 'linked')
        link(data / 'raw', alias)
        import write_guard
        write_guard.install(data)
        for path in (store / 'x', data / 'raw' / 'linked' / 'x', alias / 'x'):
            try:
                path.write_text('new')
                raise SystemExit(f'written: {path}')
            except write_guard.RealDataWrite:
                pass
    """, data, store, tmp_path / "alias"))
    assert not list(store.iterdir()) and not (data / "raw" / "x").exists()


def test_pytest_without_conftest_names_the_path_and_the_test_and_keeps_a_list(tmp_path):
    data = stand_in(tmp_path)
    log = tmp_path / "offenders.log"
    test = tmp_path / "suite" / "test_offender.py"
    test.parent.mkdir()
    test.write_text(textwrap.dedent(f"""
        import write_guard
        write_guard.install(r"{data}", r"{log}")

        def test_writes_the_data():
            try:
                open(r"{data / 'raw' / 'x.json'}", "w")
            except Exception:
                pass                                  # swallowed, as some code does: the list still has it

        def test_writes_it_openly():
            open(r"{data / 'raw' / 'y.json'}", "w")
    """), encoding="utf-8")
    result = child("", test, test_name=None, pytest_args=["-m", "pytest", "--noconftest", "-q", "-p", "no:cacheprovider"])
    assert result.returncode == 1, result.stdout + result.stderr
    assert "a test tried to write the real data" in result.stdout and "test_writes_it_openly" in result.stdout
    listed = log.read_text(encoding="utf-8")
    assert "x.json" in listed and "test_writes_the_data" in listed and "y.json" in listed
    assert not (data / "raw" / "x.json").exists() and not (data / "raw" / "y.json").exists()
