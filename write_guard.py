"""F17: no test writes the real data. config.py installs this only when pytest is loaded or PYTEST_CURRENT_TEST is set; a normal run never
imports it, so a scheduled refresh cannot be stopped by it.

Guarded: <data>/raw, processed, constituents and labeling, resolved through links (a worktree's data folders are junctions into the main
checkout), with the linked folders one level below them. <data> itself is not guarded: it also holds the ingester source and __pycache__.
The folders are fixed at install time from the code's own location, so a test that points config.DATA_ROOT at a temporary folder can write
there and still cannot write the real one.

Refused (Python audit events): open for writing, rename/replace (source or target), remove, rmdir, rmtree, truncate, mkdir of a folder that
does not exist, link, symlink, junction, CopyFile2.

NOT seen: native code that opens a path itself (pyarrow or pandas writing Parquet straight to a path, sqlite3, other C extensions) -- the
project's atomic writer ends in os.replace, which is seen; a child process that never imports config, or one started with an environment
without PYTEST_CURRENT_TEST; anything run outside pytest.
"""
from __future__ import annotations

import os
import sys

NAMES = ("raw", "processed", "constituents", "labeling")

_guarded: set[str] = set()
_log: str | None = None
_hooked = False


class RealDataWrite(RuntimeError):
    """Not an OSError on purpose: code that tolerates a failing disk must not swallow this."""


def _resolve(path) -> str:
    return os.path.normcase(os.path.realpath(os.fsdecode(os.fspath(path))))


def _roots(data_dir) -> set[str]:
    data_dir = os.fspath(data_dir)
    parents = {data_dir}
    processed = os.path.join(data_dir, "processed")
    if os.path.isdir(processed):                       # a worktree: the folder `processed` links into holds the main checkout's data
        parents.add(os.path.dirname(os.path.realpath(processed)))
    roots = {_resolve(os.path.join(parent, name)) for parent in parents for name in NAMES}
    for name in NAMES:                                 # e.g. raw/bhavcopy is a link of its own in a worktree
        try:
            with os.scandir(os.path.join(data_dir, name)) as entries:
                roots.update(_resolve(e.path) for e in entries if e.is_dir())
        except OSError:
            pass
    return roots


def is_guarded(path) -> bool:
    target = _resolve(path)
    return any(target == root or target.startswith(root + os.sep) for root in _guarded)


def _targets(event: str, args: tuple) -> tuple:
    """The paths the event would change."""
    if event == "open":
        path, _mode, flags = args
        writing = isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC)
        return (path,) if writing else ()
    if event == "os.mkdir":
        return () if os.path.isdir(args[0]) else (args[0],)          # mkdir(exist_ok=True) on an existing folder writes nothing
    if event in ("os.remove", "os.rmdir", "os.truncate", "shutil.rmtree"):
        return (args[0],)
    if event in ("os.rename", "os.link", "_winapi.CopyFile2"):       # os.rename is also os.replace
        return (args[1],) if event == "_winapi.CopyFile2" else (args[0], args[1])
    if event in ("os.symlink", "_winapi.CreateJunction"):
        return (args[1],)                                            # the link being made
    return ()


_EVENTS = frozenset({"open", "os.mkdir", "os.remove", "os.rmdir", "os.truncate", "shutil.rmtree", "os.rename", "os.link",
                     "os.symlink", "_winapi.CopyFile2", "_winapi.CreateJunction"})


def _hook(event: str, args: tuple) -> None:
    if event not in _EVENTS:
        return
    try:
        hit = next((p for p in _targets(event, args) if isinstance(p, (str, bytes, os.PathLike)) and is_guarded(p)), None)
    except (OSError, ValueError, TypeError):
        return
    if hit is None:
        return
    test = os.environ.get("PYTEST_CURRENT_TEST") or "no test running (collection or import)"
    message = f"a test tried to write the real data: {event} {os.fsdecode(os.fspath(hit))} [{test}]"
    if _log:                                           # kept even when the code under test swallows the error: the list of offenders
        try:
            os.makedirs(os.path.dirname(_log), exist_ok=True)
            with open(_log, "a", encoding="utf-8") as fh:
                fh.write(message + "\n")
        except OSError:
            pass
    raise RealDataWrite(message)


def install(data_dir, log=None) -> None:
    global _hooked, _log
    _guarded.update(_roots(data_dir))
    if log is not None:
        _log = os.fspath(log)
    if not _hooked:                                    # an audit hook cannot be removed: add it once
        sys.addaudithook(_hook)
        _hooked = True
