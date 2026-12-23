"""
LYNX canonical configuration. Every path, every environment-dependent
value, lives here and nowhere else. If a module needs to know where
something is, it imports from this file — it never constructs a path
itself.
"""

from pathlib import Path
import os
import subprocess
import re
import sys
from dotenv import load_dotenv

load_dotenv()  # reads .env if present; never commits secrets

# ── Root ─────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent

# F17: under pytest (also a child process of a test) writes to the real data folders are refused, see write_guard.py.
# In a normal run nothing is imported or installed.
if "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ:
    import write_guard
    write_guard.install(PROJECT_ROOT / "data", PROJECT_ROOT / "logs" / "test_write_guard.log")

# ── Data ─────────────────────────────────────────────────────────
DATA_ROOT = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_ROOT / "raw"
PROCESSED_DATA_DIR = DATA_ROOT / "processed"
CONSTITUENTS_DIR = DATA_ROOT / "constituents"

BHAVCOPY_DIR = RAW_DATA_DIR / "bhavcopy"
FNO_BHAVCOPY_DIR = RAW_DATA_DIR / "fno_bhavcopy"
FNO_BAN_DIR = RAW_DATA_DIR / "fno_ban"
NSDL_FPI_DIR = RAW_DATA_DIR / "nsdl_fpi"
SEC_LIST_DIR = RAW_DATA_DIR / "sec_list"             # daily security list: the price band per security per date
SEC_NAMES_DIR = RAW_DATA_DIR / "sec_names"           # SEC-NAMES: the company name the same list carried on each date
PRICE_BAND_HITS_DIR = RAW_DATA_DIR / "price_band_hits"   # PR-zip bh file: securities that hit their band that day
SHP_DIR = RAW_DATA_DIR / "shp"                       # per-symbol shareholding-pattern filings with promoter encumbrance
FII_DII_DIR = RAW_DATA_DIR / "fii_dii"
DELIVERY_DIR = RAW_DATA_DIR / "delivery"
ANNOUNCEMENTS_DIR = RAW_DATA_DIR / "announcements"
ANNOUNCEMENTS_PROVISIONAL_DIR = RAW_DATA_DIR / "_announcements_provisional"   # ANN-1: the unfinished day, read by the daily corporate-actions step only
# R27-L0: hand-labelling samples and labels (teammates' notes; ignored by git).
LABELING_DIR = Path(os.getenv("LYNX_LABELING_DIR") or DATA_ROOT / "labeling")

# Ingestion audit trail (one JSONL per dataset) and run logs.
MANIFEST_DIR = RAW_DATA_DIR / "_manifests"
LOG_DIR = PROJECT_ROOT / "logs"
# Measured publication times of daily sources (data/publication_monitor.py): append-only first-seen evidence.
PUBLICATION_LOG_DIR = RAW_DATA_DIR / "_publication"

CORPORATE_ACTIONS_DIR = RAW_DATA_DIR / "corporate_actions"   # per-symbol raw corporate-action files (Stage 4 input)
CORPORATE_ACTIONS_LOG = PROCESSED_DATA_DIR / "corporate_actions.parquet"
CORP_ACTIONS_REFUSED_PATH = RAW_DATA_DIR / "_manifests" / "corporate_actions_refused.json"   # CA-FOLLOW-UP: refused notices, until cleared
PIT_FEATURE_STORE = PROCESSED_DATA_DIR / "pit_features.parquet"

# Stage 4 (adjusted prices, one file per symbol) and Stage 5 (PIT universe,
# one file per year) live as Parquet, not in Postgres.
ADJUSTED_PRICES_DIR = PROCESSED_DATA_DIR / "adjusted"
UNIVERSE_DIR = PROCESSED_DATA_DIR / "universe"
FORWARD_LOG_DIR = PROCESSED_DATA_DIR / "forward_log"          # R24-1: the forward paper log (its own folder; the old paper_log is untouched)
FORWARD_LOG_HEAD_FILE = PROJECT_ROOT / "docs" / "vanta" / "forward_log_head.txt"     # the latest block hash; the owner commits it
FORWARD_LOG_REHEARSAL_DIR = PROCESSED_DATA_DIR / "forward_log_rehearsal"     # R24-2: trial runs on real data; never the real log folder
KG_DIR = PROCESSED_DATA_DIR / "kg"     # R27-K2: knowledge-graph edge files (edges/<type>__<version>.parquet); versioned, never overwritten
PRISM_DIR = PROCESSED_DATA_DIR / "prism"     # R27-P1: PRISM pretraining outputs (nothing is written there by the P1 pipeline)
SIGNALFORGE_OHLCV_DIR = Path(os.environ["SIGNALFORGE_OHLCV_DIR"]) if os.environ.get("SIGNALFORGE_OHLCV_DIR") else None     # R27-P1: read-only US daily files; None when unset, never a default path
PRISM_MLFLOW_URI = (PRISM_DIR / "mlruns").as_uri()     # R27-P2: local MLflow file store for PRISM runs


# R25-1: the Python 3.12 interpreter scripts/ci_equivalent.py builds its fresh venv from (a path or a name; None = pass --python).
CI_PYTHON = os.getenv("LYNX_CI_PYTHON") or None


# R23-1a (DATA-9): master-key custody. The key itself is never in the repo, the database or this file: only where to find it.
MASTER_KEY_FILE = os.getenv("LYNX_MASTER_KEY_FILE") or None          # path of a file holding the base64 master key (outside the repo), or None
MASTER_KEY_ENV = "LYNX_MASTER_KEY"                                   # else the environment variable with the base64 master key
KEY_STORE_FILE = os.getenv("LYNX_KEY_STORE_FILE") or None            # the wrapped data keys (never the master key)


# R26: the owner's notes file; a failed daily data refresh puts a dated notice under its first line. No default: unset means the notice goes to logs/.
OWNER_FILE = os.getenv("LYNX_OWNER_FILE") or None


def nse_holidays_path(year: int) -> Path:
    """R24-1 round 4: the committed NSE holiday list of a year (future sessions = weekdays minus these plus the special sessions)."""
    return PROJECT_ROOT / "docs" / "vanta" / f"nse_holidays_{int(year)}.json"
INDICATORS_CHECKPOINT = PROCESSED_DATA_DIR / "indicators_checkpoint.json"

# Stage 10 feature blocks: one Parquet file per symbol per block, row-aligned to that symbol's
# Stage 4 adjusted-price rows (same shape as ADJUSTED_PRICES_DIR).
FEATURE_BLOCKS_DIR = PROCESSED_DATA_DIR / "features"
DELIVERY_FEATURES_DIR = FEATURE_BLOCKS_DIR / "delivery"
FLOW_FEATURES_DIR = FEATURE_BLOCKS_DIR / "flows"
BREADTH_FEATURES_DIR = FEATURE_BLOCKS_DIR / "breadth"
PLEDGING_FEATURES_DIR = FEATURE_BLOCKS_DIR / "pledging"
PLEDGING_FEATURES_CHECKPOINT = PROCESSED_DATA_DIR / "pledging_features_checkpoint.json"
CIRCUIT_FEATURES_DIR = FEATURE_BLOCKS_DIR / "circuits"
CIRCUIT_FEATURES_CHECKPOINT = PROCESSED_DATA_DIR / "circuit_features_checkpoint.json"
DELIVERY_FEATURES_CHECKPOINT = PROCESSED_DATA_DIR / "delivery_features_checkpoint.json"
FNO_FEATURES_DIR = FEATURE_BLOCKS_DIR / "fno"
FNO_FEATURES_CHECKPOINT = PROCESSED_DATA_DIR / "fno_features_checkpoint.json"

# ── Database ─────────────────────────────────────────────────────
# One path. Every module reads this, none construct their own.
# There is deliberately NO default. The old fallback (localhost:5432) is the native
# PostgreSQL_For_Odoo service, not the LYNX container (published on 5433), so a missing
# .env silently connected to the wrong database. The check is lazy (on access, not on
# import) because most stages are Parquet-only and import config for paths alone, and CI
# has no .env.
def _require_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Define it in .env (see .env.example); there is no default "
            "by design. On this machine it must point at the LYNX container on host port 5433."
        )
    return url


# ── API (APP-1) ──────────────────────────────────────────────────
# The read-only API serves this one file and computes nothing. The token-hash file and the allowed origins come from .env, lazily
# (below): importing config never needs them. API_TOKEN_HASHES_PATH has no default: unset -> None -> every protected endpoint 503.
SIGNAL_SNAPSHOT_PATH = PROCESSED_DATA_DIR / "signal_snapshot" / "latest.json"
ENROLMENT_CODE_TTL_S = 3600                          # P-ENROL: a single-use enrolment code lives this long (never over 24 h)


def _api_token_hashes_path():
    """The token-hash file. A path inside this repository must be one .gitignore covers: under data/processed/ or data/raw/, or under data/ with
    `token_hashes` in the file name. Anywhere outside the repository is fine. The error names the variable, never the value."""
    raw = os.getenv("API_TOKEN_HASHES_PATH", "").strip()
    if not raw:
        return None
    path = Path(raw)
    resolved = Path(os.path.normcase(str(path.resolve())))
    root = Path(os.path.normcase(str(PROJECT_ROOT.resolve())))
    if resolved == root or root in resolved.parents:
        data = root / "data"
        covered = (data / "processed" in resolved.parents or data / "raw" in resolved.parents
                   or (data in resolved.parents and "token_hashes" in resolved.name))
        if not covered:
            raise RuntimeError("API_TOKEN_HASHES_PATH points inside the repository where a token-hash file could be committed; use a path under "
                               "data/processed/, data/raw/ or data/ with 'token_hashes' in the file name, or a path outside the repository")
        if _git_tracks(path, PROJECT_ROOT):
            raise RuntimeError("API_TOKEN_HASHES_PATH names a file that git tracks (it is committed); untrack it (git rm --cached) and use a path "
                               "outside version control")
    return path


_GIT_VERDICTS: dict = {}      # (root, path) -> bool, for the life of the process: the setting is read on every authenticated request


def _git_tracks(path: Path, root: Path) -> bool:
    """True when git tracks `path` (a file inside the repository `root`). If git is missing, the call fails or `root` is not a repository, the answer
    is False: the .gitignore rule above is then the only protection. The verdict is cached per path for the life of the process, so `git` runs at most
    once per path however many requests read the setting (a file committed later is noticed after a restart)."""
    key = (str(root), str(path))
    if key not in _GIT_VERDICTS:
        _GIT_VERDICTS[key] = _git_tracks_uncached(path, root)
    return _GIT_VERDICTS[key]


def _git_tracks_uncached(path: Path, root: Path) -> bool:
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
        done = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", "--", rel], capture_output=True, text=True, timeout=10)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return done.returncode == 0

def _snapshot_path_setting(name: str, outside_repo: bool):
    """P-EXPORT: a path from .env with NO default (unset or blank -> None). The signing key must lie outside the repository (the error names the
    variable, never the value). The public trusted-key file may be anywhere."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    path = Path(raw)
    if outside_repo:
        try:
            path.resolve().relative_to(PROJECT_ROOT.resolve())
        except ValueError:
            return path
        raise RuntimeError(f"{name} points inside the repository; the signing key must live outside it")
    return path


def _api_allowed_origins() -> list[str]:
    origins = [o.strip() for o in os.getenv("API_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    if "*" in origins:
        raise RuntimeError("API_ALLOWED_ORIGINS must list origins; a wildcard is not allowed")
    return origins


# ── Redis and Neo4j (dev compose, 127.0.0.1 only) ────────────────
# No default password, ever: unset -> RuntimeError on access (lazy, so importing config never needs them). docker-compose.yml takes the
# same variables from .env and refuses to start without them.
def _require_env(name: str) -> str:
    value = os.getenv(name, "")
    if not value:
        raise RuntimeError(f"{name} is not set. Define it in .env (see .env.example); there is no default by design.")
    return value


def _port_env(name: str, default: int) -> int:
    """An integer 1..65535 from the environment (unset: `default`). Anything else, empty included, raises and names the variable, never its value:
    a port is pasted into a URL, so `1@evil.example` would otherwise move the host (and the password with it)."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    text = raw.strip()
    if re.fullmatch(r"[0-9]{1,5}", text) and 1 <= int(text) <= 65535:
        return int(text)
    raise RuntimeError(f"{name} must be an integer from 1 to 65535")


def _redis_url() -> str:
    from urllib.parse import quote
    port = _port_env("REDIS_HOST_PORT", 6379)
    return f"redis://:{quote(_require_env('REDIS_PASSWORD'), safe='')}@127.0.0.1:{port}/0"


def _accounting_retention_years():
    """R23-1b: how many years consent records and payment references are kept after an account is deleted. NO default: unset (or blank) -> None, never 0.
    A value that is not a whole number from 1 to 50 raises and names the variable, never its value."""
    raw = os.environ.get("ACCOUNTING_RETENTION_YEARS")
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    if re.fullmatch(r"[0-9]{1,3}", text) and 1 <= int(text) <= 50:
        return int(text)
    raise RuntimeError("ACCOUNTING_RETENTION_YEARS must be a whole number of years from 1 to 50")


_KNOWN_ENVS = ("development", "test", "production")


def __getattr__(name: str):
    """PEP 562: `config.DATABASE_URL` / `from config import DATABASE_URL` resolves (and can raise) lazily; so do the API settings."""
    if name == "DATABASE_URL":
        return _require_database_url()
    if name == "API_TOKEN_HASHES_PATH":
        return _api_token_hashes_path()
    if name == "SNAPSHOT_SIGNING_KEY_FILE":
        return _snapshot_path_setting("SNAPSHOT_SIGNING_KEY_FILE", outside_repo=True)
    if name == "SNAPSHOT_TRUSTED_KEYS_PATH":
        return _snapshot_path_setting("SNAPSHOT_TRUSTED_KEYS_PATH", outside_repo=False)
    if name == "SNAPSHOT_KEY_ID":
        return (os.environ.get("SNAPSHOT_KEY_ID") or "").strip() or None
    if name == "ACCOUNTING_RETENTION_YEARS":
        return _accounting_retention_years()
    if name == "LYNX_ENV":
        env = (os.environ.get("LYNX_ENV") or "development").strip().lower()
        if env not in _KNOWN_ENVS:                                             # "prod" or "live" must not silently mean "not production"
            raise RuntimeError("LYNX_ENV must be one of: " + ", ".join(_KNOWN_ENVS) + " (the value is not echoed)")
        return env
    if name == "WEBAUTHN_RP_ID":
        return _require_env("WEBAUTHN_RP_ID")
    if name == "WEBAUTHN_ORIGIN":
        return _require_env("WEBAUTHN_ORIGIN")
    if name == "WEBAUTHN_RP_NAME":
        return _require_env("WEBAUTHN_RP_NAME")
    if name == "API_ALLOWED_ORIGINS":
        return _api_allowed_origins()
    if name == "REDIS_URL":
        return _redis_url()
    if name == "NEO4J_USER":
        return _require_env("NEO4J_USER")
    if name == "NEO4J_PASSWORD":
        return _require_env("NEO4J_PASSWORD")
    if name == "NEO4J_URI":
        return "bolt://127.0.0.1:7687"
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def get_db_connection():
    """Open a psycopg2 connection to DATABASE_URL. Caller owns closing it."""
    url = _require_database_url()  # first: a missing URL must raise even where psycopg2 isn't installed
    import psycopg2  # lazy: keeps config importable where psycopg2 isn't installed (Kaggle/Colab)

    return psycopg2.connect(url)

# ── Models ───────────────────────────────────────────────────────
MODELS_ROOT = PROJECT_ROOT / "models"
CHECKPOINT_DIR = MODELS_ROOT / "checkpoints"
GRAPH_SNAPSHOT_DIR = MODELS_ROOT / "graph" / "snapshots"

# ── Cost model ───────────────────────────────────────────────────
COST_RATES_FILE = PROJECT_ROOT / "costs" / "rates.yaml"

# ── Walk-forward ─────────────────────────────────────────────────
# Per-horizon embargo, in trading days. Never hardcode this elsewhere —
# Correction 2 in the v3 doc exists because a hardcoded embargo was
# too short for its label horizon.
EMBARGO_DAYS = {
    "intraday": 1,
    "swing": 5,
    "longterm": 60,
}

# ── Hardware ─────────────────────────────────────────────────────
LOCAL_GPU_VRAM_GB = 4.3
LLM_MODEL_NAME = "Qwen/Qwen3-4B"                    # L1 (LLM_PREREG O-2): the official Qwen organisation's checkpoint, not a third-party repack
LLM_MODEL_REVISION = None                           # the repository revision hash; LEAD pins it at download, nothing runs for real while it is None
LLM_WEIGHTS_DIR = Path(os.getenv("LYNX_LLM_WEIGHTS_DIR") or DATA_ROOT / "llm_weights")   # outside git; never inside the labeling folder
LLM_OUTPUT_DIR = Path(os.getenv("LYNX_LLM_OUTPUT_DIR") or PROCESSED_DATA_DIR / "llm")    # one new versioned folder per extraction run
LLM_MLFLOW_URI = (LLM_OUTPUT_DIR / "mlruns").as_uri()                                  # L3: local MLflow file store (OWNER AA.2); no server, nothing leaves the machine

# ── Directory creation ───────────────────────────────────────────
def ensure_directories() -> None:
    """Call once at startup. Creates every directory this config
    references, if it doesn't already exist."""
    for path in [
        RAW_DATA_DIR, PROCESSED_DATA_DIR, CONSTITUENTS_DIR,
        BHAVCOPY_DIR, FNO_BHAVCOPY_DIR, FNO_BAN_DIR, DELIVERY_DIR, ANNOUNCEMENTS_DIR,
        CHECKPOINT_DIR, GRAPH_SNAPSHOT_DIR,
    ]:
        path.mkdir(parents=True, exist_ok=True)


if __name__ == "__main__":
    ensure_directories()
    print(f"PROJECT_ROOT: {PROJECT_ROOT}")
    print(f"DATABASE_URL: {_require_database_url().rsplit('@', 1)[-1]}")  # host/db only, never the credentials
    print(f"EMBARGO_DAYS: {EMBARGO_DAYS}")
    print("All directories created/confirmed.")