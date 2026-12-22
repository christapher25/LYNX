"""L4c: the model reads the locked test items in one run only, under a configuration that was committed before.

docs/llm/test_config_v1.json (written by LEAD when the prompt is chosen; never by this code) holds template_sha256, model_id, model_revision,
settings_sha256, symbol_master_sha256 and code_commit. The run is refused unless the file is committed, unchanged, and equal to the run, and the code
paths are those of code_commit (the file cannot name the commit that holds it). The start is appended to the tracked ledger before the first item."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import config

CONFIG_FILE = "docs/llm/test_config_v1.json"
CODE_PATHS = ("llm", "scripts/llm_extract.py", "scripts/llm_prompt_dev.py", "data/publication.py", "api/privacy/scrubber.py", "config.py")
KEYS = ("template_sha256", "model_id", "model_revision", "settings_sha256", "symbol_master_sha256")


class LockRefused(ValueError):
    pass


def runs_path(ledger_dir=None) -> Path:
    return Path(ledger_dir or config.LLM_LEDGER_DIR) / "test_runs.jsonl"


def read_runs(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]     # a broken line stops everything


def _git(root, *args) -> int:
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True, timeout=60).returncode


def refuse_linked_worktree(root=None) -> None:
    """Each checkout has its own docs/llm/ledger, so a linked worktree would have an empty one and could run or open the test again."""
    root = Path(root or config.PROJECT_ROOT)
    try:
        dirs = [subprocess.run(["git", "rev-parse", flag], cwd=str(root), capture_output=True, text=True, timeout=60, check=True).stdout.strip()
                for flag in ("--git-dir", "--git-common-dir")]
    except (OSError, subprocess.SubprocessError):
        raise LockRefused(f"git cannot say whether {root} is a linked worktree: refused") from None
    if (root / dirs[0]).resolve() != (root / dirs[1]).resolve():
        raise LockRefused(f"{root} is a linked worktree: the test and the prompt development are run in the main checkout, which holds the ledger")


def check_config(values: dict, root) -> None:
    root = Path(root)
    if not (root / CONFIG_FILE).is_file():
        raise LockRefused(f"{CONFIG_FILE} does not exist: the test configuration is committed before any test item is read")
    if _git(root, "cat-file", "-e", f"HEAD:{CONFIG_FILE}") or _git(root, "diff", "--quiet", "HEAD", "--", CONFIG_FILE):
        raise LockRefused(f"{CONFIG_FILE} is not committed as it stands")
    try:
        wanted = json.loads((root / CONFIG_FILE).read_text(encoding="utf-8"))
        other = [k for k in KEYS if wanted[k] != values[k]]
        commit = str(wanted["code_commit"])
    except (ValueError, KeyError, TypeError):
        raise LockRefused(f"{CONFIG_FILE} is unreadable or lacks a setting") from None
    if other:
        raise LockRefused(f"the run differs from {CONFIG_FILE}: {', '.join(other)}")
    if _git(root, "diff", "--quiet", commit, "--", *CODE_PATHS):
        raise LockRefused(f"the code differs from the configured commit {commit[:12]}")


def record_start(path: Path, folder: Path, values: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"run": folder.name, **values, "started_at": datetime.now(timezone.utc).isoformat()}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
        fh.flush()


def check_recorded(path: Path, folder_name: str, run: dict) -> None:
    """The evaluator's side: this run folder is the recorded test run, with the same hashes."""
    want = {"run": folder_name, "input_sha256": run["input_sha256"], "template_sha256": run["template_sha256"],
            "settings_sha256": run["settings_sha256"], "model_id": run["model"]["id"], "model_revision": run["model"]["revision"]}
    if not any(all(rec.get(k) == v for k, v in want.items()) for rec in read_runs(path)):
        raise LockRefused("this extraction run is not the one recorded for the test")
