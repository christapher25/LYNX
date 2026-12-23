"""History guard: prove a refresh did not rewrite history.

    python -m scripts.history_guard snapshot [--cutoff 2026-09-29] [--skip-db]
    python -m scripts.history_guard verify   [--only NAME ...]

`snapshot` records, per dataset and per symbol (or file), a digest of every column over the rows dated on or before
the cutoff, plus the row count and a digest of the date column. `verify` recomputes them and exits 1 listing every
difference. Rows dated after the cutoff are never compared, so new data is always fine.

Datasets (snapshot file logs/history_guard/<name>.json): corporate_actions (one file per symbol, by ex_date),
adjusted (Stage 4), universe (Stage 5, one file per year <= the cutoff year), features_<block> (one entry per Parquet),
indicators (Postgres, rows with date <= cutoff, read-only SELECTs).

NEW action (R20-15): a usable adjustment_factor and B < ex_date <= L as calendar days, where B is the last price date on disk when
the snapshot was taken (_index.json last_price_date; for the 2026-12-08 baseline, BASELINE_CORRECTION) and L the last price date
now. The baseline's adjusted prices already hold every action with ex_date <= B (also one NSE published late: that is a changed
history), and one after L has not taken effect. A missing or unreadable B, an unknown L, B < cutoff or B > L: one failure line and
no action counts as new (never a fallback to the cutoff).

The single exemption: in `adjusted`, the backward-adjusted columns (ADJ_* and ADJUSTMENT_APPLIED, as produced by
data/adjust_prices.py) of a symbol with a NEW action. Such differences are reported as ALLOWED. Anything else fails: unadjusted
columns of that symbol, any other symbol, added or removed rows, universe, features, indicators.

R20-13 (owner order G): in features_delivery and features_fno, the FACTOR_DERIVED_COLUMNS of a symbol with a NEW split or bonus
may differ, and only if they are REPRODUCED from raw inputs with the production feature code: with every action ex_date <= B they
give exactly the snapshot digest, with every reached action exactly the current digest, and the adjusted history is rebuilt
exactly on both sides (see DerivedChecker). Reported as ALLOWED "new-action derived (reproduced)". No flag: always on.

Universe status columns (LAST_DATE, IS_DELISTED, TERMINAL_VALUE) are compared only for symbols already delisted at
snapshot time (LAST_DATE before the cutoff); for still-active symbols they legitimately move with the data end.

Read-only on data: the only thing written is the snapshot JSON under the output directory.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator

import pandas as pd
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DEFAULT_CUTOFF = "2026-09-29"
INDEX_NAME = "_index"
NEW_ACTION_LABEL = "(symbol has a new corporate action; derived from adjusted columns?)"
# R20-15: B (the last price date when the snapshot was taken) for the 2026-12-08 baseline, whose index has no last_price_date. Used
# only if its created and cutoff both equal the index's.
BASELINE_CORRECTION = Path(__file__).resolve().parent.parent / "docs" / "agent-team" / "corrections" / "2026-12-08_guard_baseline.json"
DATE_COLUMNS = ("DATE", "date", "ex_date")
UNIVERSE_KEY_COLUMNS = ["SYMBOL", "RANK", "AVG_TURNOVER", "FIRST_DATE"]
UNIVERSE_STATUS_COLUMNS = ["LAST_DATE", "IS_DELISTED", "TERMINAL_VALUE"]
REPARSE = "owner-approved reparse"
REPARSE_DERIVED = "owner-approved reparse (derived)"
NEW_DERIVED = "new-action derived (reproduced)"
QUALIFYING_TYPES = frozenset({"split", "bonus"})
# R21-4: per-symbol feature columns computed with the Stage 4 factor (ADJ_VOLUME / VOLUME). Pinned against the blocks by a test.
FACTOR_DERIVED_COLUMNS = {
    # features/blocks/delivery.py: adjusted_qty = deliv_qty * volume_adj_factor -> delivery_qty_ratio_20d
    "features_delivery": frozenset({"delivery_qty_ratio_20d"}),
    # features/blocks/fno.py: oi = fut_oi_raw * volume_adj_factor -> fut_oi, fut_oi_chg_1d/5d, fut_oi_ratio_20d
    "features_fno": frozenset({"fut_oi", "fut_oi_chg_1d", "fut_oi_chg_5d", "fut_oi_ratio_20d"}),
}


def adjusted_columns() -> frozenset[str]:
    """The backward-adjusted columns, taken from data/adjust_prices.py (its single source of truth)."""
    from data.adjust_prices import PRICE_COLS
    return frozenset({f"ADJ_{c}" for c in PRICE_COLS} | {"ADJ_CLOSE", "ADJ_VOLUME", "ADJUSTMENT_APPLIED"})


@dataclass
class Sources:
    actions_dir: Path
    adjusted_dir: Path
    universe_dir: Path
    features_dir: Path
    out_dir: Path
    # cutoff -> iterable of (symbol, DataFrame[date, <indicator columns>]) with rows dated <= cutoff. None: no indicators dataset.
    indicator_reader: Callable[[str], Iterable[tuple[str, pd.DataFrame]]] | None = None
    # R20-13: raw inputs for the new-action derived rule (read only when a unit needs it). None: the rule fails such units.
    bhavcopy_dir: Path | None = None
    delivery_dir: Path | None = None
    fno_bhavcopy_dir: Path | None = None
    fno_ban_dir: Path | None = None


def default_sources(skip_db: bool = False) -> Sources:
    import config
    return Sources(
        actions_dir=config.CORPORATE_ACTIONS_DIR,
        adjusted_dir=config.ADJUSTED_PRICES_DIR,
        universe_dir=config.UNIVERSE_DIR,
        features_dir=config.FEATURE_BLOCKS_DIR,
        out_dir=config.LOG_DIR / "history_guard",
        indicator_reader=None if skip_db else postgres_indicator_reader,
        bhavcopy_dir=config.BHAVCOPY_DIR,
        delivery_dir=config.DELIVERY_DIR,
        fno_bhavcopy_dir=config.FNO_BHAVCOPY_DIR,
        fno_ban_dir=config.FNO_BAN_DIR,
    )


def postgres_indicator_reader(cutoff: str) -> Iterator[tuple[str, pd.DataFrame]]:
    """Read-only: one SELECT per symbol, rows with date <= cutoff, ordered by date."""
    from config import get_db_connection
    from signals.indicators import INDICATOR_COLUMNS, INDICATORS_TABLE
    conn = get_db_connection()
    try:
        conn.set_session(readonly=True, autocommit=True)
        cols = ["date", *INDICATOR_COLUMNS]
        with conn.cursor() as cur:
            cur.execute(f"SELECT DISTINCT symbol FROM {INDICATORS_TABLE} WHERE date <= %s ORDER BY symbol", (cutoff,))
            symbols = [r[0] for r in cur.fetchall()]
        for symbol in symbols:
            with conn.cursor() as cur:
                cur.execute(f"SELECT {', '.join(cols)} FROM {INDICATORS_TABLE} WHERE symbol = %s AND date <= %s ORDER BY date",
                            (symbol, cutoff))
                frame = pd.DataFrame(cur.fetchall(), columns=cols)
            frame["date"] = pd.to_datetime(frame["date"])
            yield symbol, frame
    finally:
        conn.close()


# ----------------------------------------------------------------------------------------------- digests
def _digest_series(series: pd.Series) -> str:
    try:
        hashed = pd.util.hash_pandas_object(series, index=False).to_numpy()
    except TypeError:  # unhashable objects in an object column: fall back to their text
        hashed = pd.util.hash_pandas_object(series.astype(str), index=False).to_numpy()
    return hashlib.sha256(hashed.tobytes()).hexdigest()[:32]


def _date_column(frame: pd.DataFrame) -> str | None:
    return next((c for c in DATE_COLUMNS if c in frame.columns), None)


def _digest_frame(frame: pd.DataFrame, sort_col: str, columns: list[str] | None = None, track_all_null: bool = False) -> dict:
    frame = frame.sort_values(sort_col, kind="stable").reset_index(drop=True)
    cols = list(frame.columns) if columns is None else columns
    unit = {
        "rows": int(len(frame)),
        "columns": {c: _digest_series(frame[c]) for c in cols},
        "keys": _digest_series(frame[sort_col]),
    }
    if track_all_null:  # not part of any digest: only names the columns that held no value in the history rows
        unit["all_null"] = sorted(c for c in cols if not frame[c].notna().any())
    return unit


def _all_null_digests(rows: int) -> set[str]:
    """Digests of an all-null column of `rows` rows in every representation a Parquet round trip can produce."""
    return {
        _digest_series(pd.Series([None] * rows, dtype=object)),
        _digest_series(pd.Series([float("nan")] * rows, dtype=object)),
        _digest_series(pd.Series([float("nan")] * rows, dtype="float64")),
        _digest_series(pd.Series([pd.NaT] * rows, dtype="datetime64[ns]")),
        _digest_series(pd.Series([pd.NaT] * rows, dtype="datetime64[us]")),
    }


def _history(frame: pd.DataFrame, cutoff: pd.Timestamp) -> tuple[pd.DataFrame, str | None]:
    """Rows dated <= cutoff (rows with no date are kept, never silently dropped)."""
    col = _date_column(frame)
    if col is None:
        return frame, None
    d = pd.to_datetime(frame[col])
    return frame[(d <= cutoff) | d.isna()], col


def _file_unit(path: Path, cutoff: pd.Timestamp, track_all_null: bool = False) -> dict | None:
    frame, col = _history(pd.read_parquet(path), cutoff)
    if col is None:
        raise ValueError(f"{path}: no date column among {DATE_COLUMNS}; cannot apply a cutoff")
    return _digest_frame(frame, col, track_all_null=track_all_null) if len(frame) else None


def _dir_units(directory: Path, cutoff: pd.Timestamp, track_all_null: bool = False) -> dict[str, dict]:
    units = {}
    for path in sorted(directory.glob("*.parquet")):
        unit = _file_unit(path, cutoff, track_all_null)
        if unit is not None:
            units[path.stem] = unit
    return units


def _universe_units(directory: Path, cutoff: pd.Timestamp, status_symbols: dict[str, list[str]] | None = None) -> dict[str, dict]:
    """One unit per year file <= cutoff year. Key columns always; status columns only for the delisted-at-snapshot symbols."""
    units = {}
    for path in sorted(directory.glob("*.parquet")):
        if not path.stem.isdigit() or int(path.stem) > cutoff.year:
            continue
        frame = pd.read_parquet(path)
        if status_symbols is None:
            inactive = sorted(frame.loc[pd.to_datetime(frame["LAST_DATE"]) < cutoff, "SYMBOL"])
        else:
            inactive = status_symbols.get(path.stem, [])
        unit = _digest_frame(frame[UNIVERSE_KEY_COLUMNS], "SYMBOL")
        sub = frame[frame["SYMBOL"].isin(inactive)][["SYMBOL", *UNIVERSE_STATUS_COLUMNS]]
        unit["status"] = _digest_frame(sub, "SYMBOL") if len(sub) else None
        unit["status_symbols"] = list(inactive)
        units[path.stem] = unit
    return units


def _indicator_units(reader, cutoff_text: str, cutoff: pd.Timestamp) -> dict[str, dict]:
    units = {}
    for symbol, frame in reader(cutoff_text):
        frame, col = _history(frame, cutoff)
        if len(frame):
            units[symbol] = _digest_frame(frame, "date")
    return units


def dataset_names(src: Sources, include_indicators: bool = True) -> list[str]:
    names = []
    if src.actions_dir.is_dir():
        names.append("corporate_actions")
    if src.adjusted_dir.is_dir():
        names.append("adjusted")
    if src.universe_dir.is_dir():
        names.append("universe")
    if src.features_dir.is_dir():
        names += [f"features_{p.name}" for p in sorted(src.features_dir.iterdir()) if p.is_dir()]
    if include_indicators and src.indicator_reader is not None:
        names.append("indicators")
    return names


def compute_units(name: str, src: Sources, cutoff_text: str, status_symbols: dict[str, list[str]] | None = None) -> dict[str, dict]:
    cutoff = pd.Timestamp(cutoff_text)
    if name == "corporate_actions":
        return _dir_units(src.actions_dir, cutoff, track_all_null=True)
    if name == "adjusted":
        return _dir_units(src.adjusted_dir, cutoff)
    if name == "universe":
        return _universe_units(src.universe_dir, cutoff, status_symbols)
    if name.startswith("features_"):
        return _dir_units(src.features_dir / name[len("features_"):], cutoff)
    if name == "indicators":
        if src.indicator_reader is None:
            raise RuntimeError("indicators snapshot exists but no indicator reader is available (--skip-db?)")
        return _indicator_units(src.indicator_reader, cutoff_text, cutoff)
    raise ValueError(f"unknown dataset {name!r}")


# ----------------------------------------------------------------------------------------------- snapshot
def snapshot(cutoff: str, src: Sources, force: bool = False) -> list[str]:
    """Write one JSON per dataset plus _index.json. Refuses (FileExistsError, nothing written) if any of them exists, unless
    force: a second snapshot after a refresh would silently re-baseline the very history it is meant to protect."""
    pd.Timestamp(cutoff)  # validates
    names = dataset_names(src)
    wanted = [src.out_dir / f"{n}.json" for n in names] + [src.out_dir / f"{INDEX_NAME}.json"]
    existing = [p.name for p in wanted if p.exists()]
    if existing and not force:
        raise FileExistsError(f"snapshot already exists in {src.out_dir} ({existing[:6]}); refusing to re-baseline. "
                              "Pass --force only if you mean to accept the current history as the new baseline.")
    last = None
    if src.bhavcopy_dir is not None:  # R20-15: B; a configured directory that gives no date refuses the snapshot, nothing written
        try:
            last = str(_market_last_date(src.bhavcopy_dir).date())
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"cannot read the last price date from {src.bhavcopy_dir} ({type(exc).__name__}: {exc}); "
                             "snapshot refused, nothing written") from exc
    src.out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name in names:
        units = compute_units(name, src, cutoff)
        payload = {"dataset": name, "cutoff": cutoff, "units": units}
        (src.out_dir / f"{name}.json").write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")
        logger.info("snapshot {}: {:,} unit(s), {:,} row(s) <= {}", name, len(units), sum(u["rows"] for u in units.values()), cutoff)
        written.append(name)
    index = {"cutoff": cutoff, "created": datetime.now(timezone.utc).isoformat(), "datasets": written,
             "skipped": [] if src.indicator_reader is not None else ["indicators"], "last_price_date": last}
    (src.out_dir / f"{INDEX_NAME}.json").write_text(json.dumps(index, indent=1, sort_keys=True), encoding="utf-8")
    return written


# ----------------------------------------------------------------------------------------------- verify
@dataclass
class Report:
    failures: list[str] = field(default_factory=list)
    allowed: list[str] = field(default_factory=list)
    kinds: dict[str, int] = field(default_factory=lambda: {"new-action adjusted": 0, "empty-column type": 0, "owner-approved": 0,
                                                           "owner-approved late fill": 0, REPARSE: 0, REPARSE_DERIVED: 0,
                                                           NEW_DERIVED: 0})
    exempt: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)          # warnings that are not failures (logged once each)

    def allow(self, kind: str, line: str) -> None:
        self.allowed.append(line)
        self.kinds[kind] += 1

    def merge_allowed(self, other: "Report") -> None:
        self.allowed.extend(other.allowed)
        for k, v in other.kinds.items():
            self.kinds[k] += v


def _is_new(ex_date: pd.Series, b: pd.Timestamp, last: pd.Timestamp) -> pd.Series:
    """R20-15: B < ex_date <= L as calendar days (as data.adjust_prices.split_reached_actions decides reached); NaT is never new."""
    ex = pd.to_datetime(ex_date, errors="coerce").dt.normalize()
    return (ex.notna() & (ex > pd.Timestamp(b).normalize()) & (ex <= pd.Timestamp(last).normalize())).astype(bool)


def new_action_symbols(actions_dir: Path, b: pd.Timestamp, last: pd.Timestamp) -> set[str]:
    """Symbols with a NEW action: a usable adjustment_factor (the only kind that changes adjusted prices) and B < ex_date <= L. The
    baseline's adjusted prices already hold every action with ex_date <= B; one after L has not taken effect."""
    out = set()
    if not actions_dir.is_dir():
        return out
    for path in sorted(actions_dir.glob("*.parquet")):
        df = pd.read_parquet(path, columns=["ex_date", "adjustment_factor"])
        if (_is_new(df["ex_date"], b, last) & df["adjustment_factor"].notna()).any():
            out.add(path.stem)
    return out


def _post_cutoff_factor_symbols(actions_dir: Path, cutoff: pd.Timestamp) -> set[str]:
    """Symbols with a usable factor dated after the cutoff: the ones a new-action allowance could matter for."""
    out = set()
    if not actions_dir.is_dir():
        return out
    for path in sorted(actions_dir.glob("*.parquet")):
        df = pd.read_parquet(path, columns=["ex_date", "adjustment_factor"])
        if ((pd.to_datetime(df["ex_date"], errors="coerce") > cutoff) & df["adjustment_factor"].notna()).any():
            out.add(path.stem)
    return out


def _date_text(value) -> pd.Timestamp:
    if not isinstance(value, str):
        raise ValueError(f"not a date: {value!r}")
    t = pd.Timestamp(value)
    if pd.isna(t):
        raise ValueError(f"not a date: {value!r}")
    if t.tzinfo is not None:
        raise ValueError(f"{value!r} carries a timezone; a last price date is a plain calendar day")
    return t.normalize()


def snapshot_price_date(index: dict) -> tuple[pd.Timestamp | None, str, bool]:
    """(B, source, False) from the index's last_price_date, or (no such key) from BASELINE_CORRECTION when its created and cutoff equal
    the index's. (None, reason, wrong) when it cannot be established, never the cutoff. wrong: a value is present but bad (unparseable,
    or an unreadable correction file); otherwise B is just unknown (null, no key and no matching file)."""
    if "last_price_date" in index:
        if index["last_price_date"] is None:
            return None, "the snapshot was taken without a last price date (null)", False
        try:
            return _date_text(index["last_price_date"]), "snapshot index", False
        except (ValueError, TypeError) as exc:
            return None, f"the snapshot index's last_price_date is unreadable ({exc})", True
    path = Path(BASELINE_CORRECTION)
    if not path.exists():
        return None, f"the snapshot index has no last_price_date and there is no correction file {path.name}", False
    try:
        corr = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(corr, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as exc:
        return None, f"the correction file {path.name} is unreadable ({exc})", True
    if corr.get("created") != index.get("created") or corr.get("cutoff") != index.get("cutoff"):
        return None, (f"the snapshot index has no last_price_date and the correction file {path.name} is for another snapshot "
                      "(created and cutoff must both be equal)"), False
    try:
        return _date_text(corr.get("last_price_date")), f"correction file {path.name}", False
    except (ValueError, TypeError) as exc:
        return None, f"the correction file's last_price_date is unreadable ({exc})", True


def new_action_window(index: dict, src: Sources) -> tuple[tuple[pd.Timestamp, pd.Timestamp] | None, str, bool]:
    """((B, L), "", False) or (None, reason, wrong). wrong (always a failure): B unparseable, B < cutoff, or B > L with both known
    (price files have disappeared). Otherwise B or L is unknown (a failure only if a post-cutoff factor action exists)."""
    b, why, wrong = snapshot_price_date(index)
    if wrong:
        return None, why, True
    cutoff = pd.Timestamp(index["cutoff"]).normalize()
    if b is not None and b < cutoff:
        return None, f"the snapshot's last price date (B) {b.date()} is before the cutoff {cutoff.date()}", True
    last, why_l = None, ""
    if src.bhavcopy_dir is None:
        why_l = "the last price date now (L) is unknown: no bhavcopy directory"
    else:
        try:
            last = _market_last_date(src.bhavcopy_dir).normalize()
        except Exception as exc:  # noqa: BLE001 - any failure to read L fails closed
            why_l = f"the last price date now (L) is unknown ({type(exc).__name__}: {exc})"
    if last is not None and last.tzinfo is not None:
        return None, f"the last price date now (L) {last} carries a timezone; it is not localised or converted", True
    if b is not None and last is not None and b > last:
        return None, f"the snapshot's last price date (B) {b.date()} is after the last price date now (L) {last.date()}", True
    if b is None:
        return None, why, False
    if last is None:
        return None, why_l, False
    return (b, last), "", False


def _compare_units(name: str, key: str, old: dict | None, new: dict | None, allowed_adj: set[str], adj_cols: frozenset[str],
                   report: Report, approved_adj: frozenset[str] | set[str] = frozenset(), reparse: frozenset[str] = frozenset(),
                   derived: "DerivedChecker | None" = None) -> None:
    """allowed_adj: symbols with a new factor-bearing action. Only `adjusted` ADJ_* differences for them are allowed; for any
    other failing unit of such a symbol the line is labelled (informational, still a failure). reparse: the symbols of an
    applied --expected-reparse list (empty when none is given or it is not applied). derived: the R20-13 checker (None: rule off)."""
    where = f"{name}:{key}"
    before = len(report.failures)
    try:
        _compare_units_inner(name, key, where, old, new, allowed_adj, adj_cols, report, approved_adj, reparse, derived)
    finally:
        if key in allowed_adj:
            for i in range(before, len(report.failures)):
                report.failures[i] += f" {NEW_ACTION_LABEL}"


def _empty_column_type_changes(old: dict, new: dict, changed: list[str]) -> list[str]:
    """corporate_actions only. A changed column is excusable iff the snapshot digest is that of an all-null column of the snapshot's
    row count (in any of the representations) AND the column holds no value in the history rows now (new unit's all_null)."""
    shapes = _all_null_digests(old["rows"])
    now_empty = set(new.get("all_null", []))
    return [c for c in changed if old["columns"][c] in shapes and c in now_empty]


def _compare_units_inner(name, key, where, old, new, allowed_adj, adj_cols, report, approved_adj=frozenset(),
                         reparse=frozenset(), derived=None) -> None:
    if old is None:
        report.failures.append(f"{where}: unit has rows <= cutoff now but did not at snapshot ({new['rows']} rows added)")
        return
    if new is None:
        report.failures.append(f"{where}: unit missing or has no rows <= cutoff now ({old['rows']} rows at snapshot)")
        return
    if old["rows"] != new["rows"]:
        report.failures.append(f"{where}: row count {old['rows']} -> {new['rows']} (rows <= cutoff added or removed)")
        return
    if old["keys"] != new["keys"]:
        report.failures.append(f"{where}: date column differs (same row count, different dates)")
        return
    if set(old["columns"]) != set(new["columns"]):
        report.failures.append(f"{where}: column set changed {sorted(set(old['columns']) ^ set(new['columns']))}")
        return
    changed = sorted(c for c in old["columns"] if old["columns"][c] != new["columns"][c])
    if name == "corporate_actions" and changed:
        empty = _empty_column_type_changes(old, new, changed)
        if empty:
            report.allow("empty-column type", f"{where}: empty column changed stored type {empty}")
            changed = [c for c in changed if c not in empty]
    if "status" in old or "status" in new:
        if old.get("status") != new.get("status"):
            changed.append("<delisted-status columns>")
    if not changed:
        return
    new_ok, new_detail = False, ""
    if name == "adjusted" and key in allowed_adj and all(c in adj_cols for c in changed):
        new_ok, new_detail = derived.check_adjusted(key) if derived is not None else (False, "not checked: no checker")
    if new_ok:
        report.allow("new-action adjusted", f"{where}: adjusted column(s) {changed} changed; symbol has a new corporate action after the "
                                            f"cutoff, reproduced exactly from raw prices and the action file: {new_detail}")
    elif name == "adjusted" and key in approved_adj and all(c in adj_cols for c in changed):
        report.allow("owner-approved", f"{where}: adjusted column(s) {changed} changed; owner-approved correction")
    elif name == "adjusted" and key in reparse and all(c in adj_cols for c in changed):
        report.allow(REPARSE, f"{where}: adjusted column(s) {changed} changed; owner-approved reparse")
    elif name in FACTOR_DERIVED_COLUMNS and key in reparse and all(c in FACTOR_DERIVED_COLUMNS[name] for c in changed):
        report.allow(REPARSE_DERIVED, f"{where}: factor-derived column(s) {changed} changed; owner-approved reparse")
    elif (name in FACTOR_DERIVED_COLUMNS and derived is not None and key not in reparse
          and all(c in FACTOR_DERIVED_COLUMNS[name] for c in changed)):
        ok, detail = derived.check(name, key, changed, old, new)
        if ok:
            report.allow(NEW_DERIVED, f"{where}: {detail}")
        else:
            report.failures.append(f"{where}: column(s) changed {changed}; new-action derived rule: {detail}")
    elif name == "adjusted" and key in allowed_adj:
        raw_changed = [c for c in changed if c not in adj_cols]
        if raw_changed:
            report.failures.append(f"{where}: column(s) changed {changed}; new-action rule: (raw) unadjusted column(s) {raw_changed} "
                                   "differ from the snapshot on history rows")
        else:
            report.failures.append(f"{where}: adjusted column(s) {changed} changed; new-action rule: {new_detail}")
    elif name == "universe" and reparse and changed == ["AVG_TURNOVER"]:
        report.allow(REPARSE_DERIVED, f"{where}: AVG_TURNOVER changed (membership, RANK, FIRST_DATE and delisted status "
                                      "unchanged); owner-approved reparse")
    else:
        report.failures.append(f"{where}: column(s) changed {changed}")


def load_expected(path: Path | str) -> dict:
    """Parse and validate an --expected-changes file. Raises ValueError on anything malformed (the CLI turns it into a FAIL)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read expected-changes file {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("history_cutoff"), str) or not isinstance(data.get("actions"), list):
        raise ValueError("expected-changes file needs a string history_cutoff and a list actions")
    entries = []
    for i, e in enumerate(data["actions"]):
        if not isinstance(e, dict) or not {"symbol", "ex_date", "action_type", "adjustment_factor"} <= set(e):
            raise ValueError(f"expected-changes action #{i} needs symbol, ex_date, action_type, adjustment_factor")
        f = e["adjustment_factor"]
        if f is not None and (isinstance(f, bool) or not isinstance(f, (int, float))):
            raise ValueError(f"expected-changes action #{i}: adjustment_factor must be a number or null")
        if not isinstance(e["symbol"], str) or not isinstance(e["action_type"], str):
            raise ValueError(f"expected-changes action #{i}: symbol and action_type must be strings")
        try:
            ex = pd.Timestamp(e["ex_date"])
        except (ValueError, TypeError) as exc:
            raise ValueError(f"expected-changes action #{i}: bad ex_date {e['ex_date']!r}") from exc
        entry = {"symbol": e["symbol"], "ex_date": ex.normalize(), "action_type": e["action_type"],
                 "adjustment_factor": None if f is None else round(float(f), 12)}
        if entry in entries:
            raise ValueError(f"expected-changes action #{i} is listed twice: {_describe(entry)}")
        entries.append(entry)
    return {"history_cutoff": data["history_cutoff"], "actions": entries}


def _describe(e: dict) -> str:
    return f"{e['symbol']} {e['ex_date'].date()} {e['action_type']} factor={e['adjustment_factor']}"


def _null(v) -> bool:
    if v is None or v is pd.NaT or v is pd.NA:
        return True
    try:
        return bool(pd.isna(v)) if not isinstance(v, str) else False
    except (TypeError, ValueError):
        return False


def _same_value(a, b) -> bool:
    """null equals null; numbers compared rounded to 12 places; anything else as text."""
    if _null(a) or _null(b):
        return _null(a) and _null(b)
    if isinstance(a, str) or isinstance(b, str):
        return str(a) == str(b)
    try:
        return round(float(a), 12) == round(float(b), 12)
    except (TypeError, ValueError):
        return str(a) == str(b)


def _describe_reparse(e: dict) -> str:
    return f"{e['symbol']} {e['ex_text']} {e['raw_subject']!r}"


def _reparse_rows(frame: pd.DataFrame, e: dict) -> pd.Index:
    ex = pd.to_datetime(frame["ex_date"]).dt.normalize()
    return frame.index[(ex == e["ex_date"]) & (frame["raw_subject"] == e["raw_subject"])]


def _holds(frame: pd.DataFrame, idx, values: dict) -> bool:
    return all(f in frame.columns and _same_value(frame.at[idx, f], v) for f, v in values.items())


def _restore_reparse(frame: pd.DataFrame, sym: str, entries: list[dict], report: Report) -> pd.DataFrame | None:
    """A copy of the history rows with the `old` values put back on exactly the approved rows. Each entry must match exactly one
    row and that row must hold the `new` values in every listed field; otherwise a failure naming the entry, and None."""
    frame = frame.copy()
    ok = True
    for e in entries:
        rows = _reparse_rows(frame, e)
        if len(rows) != 1:
            report.failures.append(f"corporate_actions:{sym}: approved reparse row matches {len(rows)} stored rows (need 1): "
                                   f"{_describe_reparse(e)}")
            ok = False
        elif _holds(frame, rows[0], e["new"]):
            for f, v in e["old"].items():
                if v is None and frame[f].dtype.kind == "f":
                    v = float("nan")
                elif v is not None and frame[f].dtype.kind not in "fO" :
                    frame[f] = frame[f].astype(object)
                frame.at[rows[0], f] = v
        elif _holds(frame, rows[0], e["old"]):
            report.failures.append(f"corporate_actions:{sym}: approved change not applied: {_describe_reparse(e)}")
            ok = False
        else:
            bad = [f for f in e["new"] if f not in frame.columns
                   or not (_same_value(frame.at[rows[0], f], e["new"][f]) or _same_value(frame.at[rows[0], f], e["old"][f]))]
            report.failures.append(f"corporate_actions:{sym}: approved reparse row holds neither the old nor the new values "
                                   f"(fields equal to neither: {bad or 'none; a mix of old and new'}): {_describe_reparse(e)}")
            ok = False
    return frame if ok else None


def _remove_expected(path: Path, cutoff: pd.Timestamp, entries: list[dict], report: Report,
                     reparse_entries: list[dict] | None = None) -> dict | None:
    """The unit of the file's history rows after restoring the approved reparse rows to their old values (if any) and removing
    exactly one row per expected entry; None (failure recorded) if an entry matches zero or several rows."""
    frame, col = _history(pd.read_parquet(path), cutoff)
    if reparse_entries:
        frame = _restore_reparse(frame, path.stem, reparse_entries, report)
        if frame is None:
            return None
    ex = pd.to_datetime(frame["ex_date"])
    factor = pd.to_numeric(frame["adjustment_factor"], errors="coerce").round(12)
    ok = True
    # a row dated after the cutoff is not among the history rows: it must exist in the file, and there is nothing to remove
    later = [e for e in entries if e["ex_date"] > cutoff]
    if later:
        whole = pd.read_parquet(path)
        w_ex = pd.to_datetime(whole["ex_date"]).dt.normalize()
        w_factor = pd.to_numeric(whole["adjustment_factor"], errors="coerce").round(12)
        for e in later:
            if e["adjustment_factor"] is None or int(((w_ex == e["ex_date"]) & (w_factor == e["adjustment_factor"]) & (whole["action_type"] == e["action_type"])).sum()) != 1:
                report.failures.append(f"corporate_actions:{e['symbol']}: expected action not present: {_describe(e)}")
                ok = False
    for e in (e for e in entries if e["ex_date"] <= cutoff):
        same_factor = factor.isna() if e["adjustment_factor"] is None else factor == e["adjustment_factor"]
        match = (ex == e["ex_date"]) & (frame["action_type"] == e["action_type"]) & same_factor
        if int(match.sum()) == 0:
            report.failures.append(f"corporate_actions:{e['symbol']}: expected action not present: {_describe(e)}")
            ok = False
        elif int(match.sum()) > 1:
            report.failures.append(f"corporate_actions:{e['symbol']}: expected action is ambiguous ({int(match.sum())} rows): {_describe(e)}")
            ok = False
        else:
            frame, ex, factor = frame[~match], ex[~match], factor[~match]
    if not ok:
        return None
    return _digest_frame(frame, col, track_all_null=True) if len(frame) else None


def load_fills(path: Path | str) -> dict:
    """Parse and validate an --expected-fills file (owner-approved late fills of per-symbol feature datasets). ValueError if malformed."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read expected-fills file {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("history_cutoff"), str) or not isinstance(data.get("fills"), list):
        raise ValueError("expected-fills file needs a string history_cutoff and a list fills")
    fills = []
    for i, f in enumerate(data["fills"]):
        if not isinstance(f, dict) or not {"dataset", "dates", "missing_values"} <= set(f):
            raise ValueError(f"expected-fills entry #{i} needs dataset, dates, missing_values")
        if not isinstance(f["dataset"], str) or not f["dataset"].startswith("features_"):
            raise ValueError(f"expected-fills entry #{i}: only per-symbol features_* datasets are accepted, got {f['dataset']!r}")
        if not isinstance(f["dates"], list) or not f["dates"]:
            raise ValueError(f"expected-fills entry #{i}: dates must be a non-empty list")
        try:
            dates = [pd.Timestamp(d).normalize() for d in f["dates"]]
        except (ValueError, TypeError) as exc:
            raise ValueError(f"expected-fills entry #{i}: bad date in {f['dates']!r}") from exc
        mv = f["missing_values"]
        if not isinstance(mv, dict) or not mv or not all(isinstance(k, str) for k in mv):
            raise ValueError(f"expected-fills entry #{i}: missing_values must be a non-empty object")
        for k, v in mv.items():
            if v is not None and not isinstance(v, (bool, int, float)):
                raise ValueError(f"expected-fills entry #{i}: missing value of {k!r} must be null, a boolean or a number")
        fills.append({"dataset": f["dataset"], "dates": dates, "missing_values": dict(mv)})
    return {"history_cutoff": data["history_cutoff"], "fills": fills}


_DATE_RE_TEXT = r"^\d{4}-\d{2}-\d{2}$"


def load_reparse(path: Path | str) -> dict:
    """Parse and validate an --expected-reparse file (written by scripts.apply_corp_action_reparse build-approved). ValueError if
    malformed. Returns {history_cutoff, entries: [{symbol, ex_date (Timestamp), ex_text, raw_subject, old, new}]}."""
    import re
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read expected-reparse file {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("history_cutoff"), str) or not isinstance(data.get("approved"), list):
        raise ValueError("expected-reparse file needs a string history_cutoff and a list approved")
    if not data["approved"]:
        raise ValueError("expected-reparse file: approved list is empty")
    entries, seen = [], set()
    for i, e in enumerate(data["approved"]):
        if not isinstance(e, dict) or not {"symbol", "ex_date", "raw_subject", "old", "new"} <= set(e):
            raise ValueError(f"expected-reparse entry #{i} needs symbol, ex_date, raw_subject, old, new")
        sym = e["symbol"]
        if not isinstance(sym, str) or not sym or Path(sym).name != sym or sym in (".", "..") or "/" in sym or "\\" in sym:
            raise ValueError(f"expected-reparse entry #{i}: symbol must be a plain file name, got {sym!r}")
        if not isinstance(e["raw_subject"], str):
            raise ValueError(f"expected-reparse entry #{i}: raw_subject must be a string")
        if not isinstance(e["ex_date"], str) or not re.match(_DATE_RE_TEXT, e["ex_date"]):
            raise ValueError(f"expected-reparse entry #{i}: ex_date must be YYYY-MM-DD, got {e['ex_date']!r}")
        old, new = e["old"], e["new"]
        if not isinstance(old, dict) or not isinstance(new, dict) or not old or set(old) != set(new) or "adjustment_factor" not in old:
            raise ValueError(f"expected-reparse entry #{i}: old and new must list the same fields, including adjustment_factor")
        for side in (old, new):
            for k, v in side.items():
                if v is not None and not isinstance(v, (str, int, float)):
                    raise ValueError(f"expected-reparse entry #{i}: value of {k!r} must be null, a string or a number")
        key = (sym, e["ex_date"], e["raw_subject"])
        if key in seen:
            raise ValueError(f"expected-reparse entry #{i}: duplicate {key}")
        seen.add(key)
        entries.append({"symbol": sym, "ex_date": pd.Timestamp(e["ex_date"]).normalize(), "ex_text": e["ex_date"],
                        "raw_subject": e["raw_subject"], "old": dict(old), "new": dict(new)})
    return {"history_cutoff": data["history_cutoff"], "entries": entries}


def _reparse_symbols(actions_dir: Path, reparse: dict, cutoff: pd.Timestamp, report: Report) -> tuple[dict[str, list], frozenset]:
    """Entries dated <= cutoff grouped by symbol, and the symbols to admit: empty (plus one note) when every such entry still
    holds its old values, i.e. the list has not been applied yet."""
    by_sym: dict[str, list] = {}
    for e in reparse["entries"]:
        if e["ex_date"] <= cutoff:
            by_sym.setdefault(e["symbol"], []).append(e)
    if not by_sym:
        return by_sym, frozenset()
    all_old = True
    for sym, entries in by_sym.items():
        path = actions_dir / f"{sym}.parquet"
        frame = pd.read_parquet(path) if path.exists() else None
        for e in entries:
            rows = _reparse_rows(frame, e) if frame is not None else []
            if len(rows) != 1 or not _holds(frame, rows[0], e["old"]):
                all_old = False
                break
        if not all_old:
            break
    if all_old:
        report.notes.append(f"reparse list given but not applied: all {sum(map(len, by_sym.values()))} approved row(s) dated <= "
                            f"the cutoff still hold their old values; history compared strictly")
        return by_sym, frozenset()
    return by_sym, frozenset(by_sym)


def _late_fill_unit(path: Path, cutoff: pd.Timestamp, fill: dict) -> tuple[dict, list[str]] | None:
    """The unit of the file's history rows after resetting the admitted columns, on the admitted dates only, to the value they held
    when the row was missing. None if a value cannot be put into a column (the unit then fails as before)."""
    frame, col = _history(pd.read_parquet(path), cutoff)
    if col is None:
        return None
    frame = frame.copy()
    mask = pd.to_datetime(frame[col]).dt.normalize().isin(fill["dates"])
    present = sorted({str(d.date()) for d in pd.to_datetime(frame.loc[mask, col]).dt.normalize()})
    try:
        for name, value in fill["missing_values"].items():
            if name in frame.columns:
                frame.loc[mask, name] = value
    except (TypeError, ValueError):
        return None
    return _digest_frame(frame, col), present


def _compare_late_fill(name: str, key: str, old, new, path: Path, cutoff: str, fill: dict, adj_cols, report: Report,
                       reparse: frozenset[str] = frozenset(), derived: "DerivedChecker | None" = None) -> None:
    """A unit of a listed dataset: untouched if it does not differ; ALLOWED only if masking the admitted columns on the admitted
    dates reproduces the snapshot unit in every respect (rows, keys, column set, every column digest); otherwise it fails as today.
    reparse: an applied re-parse list's symbols; their factor-derived columns are admitted in both compares. derived: the R20-13
    rule applies to the plain compare only (a unit that needs both a late fill and the rule fails)."""
    plain = Report()
    _compare_units(name, key, old, new, set(), adj_cols, plain, reparse=reparse, derived=derived)
    if not plain.failures:
        report.merge_allowed(plain)
        return
    if old is None or new is None:
        report.failures.extend(plain.failures)
        return
    masked = _late_fill_unit(path, pd.Timestamp(cutoff), fill)
    if masked is None:
        report.failures.extend(plain.failures)
        return
    after = Report()
    _compare_units(name, key, old, masked[0], set(), adj_cols, after, reparse=reparse)
    if after.failures:
        report.failures.extend(f"{f} (after masking the owner-approved late fill)" for f in after.failures)
        return
    differed = sorted(c for c in old["columns"] if old["columns"][c] != new["columns"].get(c))
    extra = ""
    if after.kinds[REPARSE_DERIVED]:
        report.kinds[REPARSE_DERIVED] += after.kinds[REPARSE_DERIVED]
        extra = f"; plus {REPARSE_DERIVED} column(s) {sorted(FACTOR_DERIVED_COLUMNS.get(name, ()))}"
    report.allow("owner-approved late fill", f"{name}:{key}: owner-approved late fill on {masked[1]}; column(s) {differed}{extra}")


# ----------------------------------------------------------------------------------------------- R20-13 new-action derived rule
def _only_derived_changed(name: str, old: dict, new: dict) -> bool:
    """Rows, keys and column set equal, and at least one column differs, every one of them factor-derived (check b)."""
    if old["rows"] != new["rows"] or old["keys"] != new["keys"] or set(old["columns"]) != set(new["columns"]):
        return False
    changed = [c for c in old["columns"] if old["columns"][c] != new["columns"][c]]
    return bool(changed) and all(c in FACTOR_DERIVED_COLUMNS[name] for c in changed)


def _market_last_date(bhavcopy_dir: Path) -> pd.Timestamp:
    """The last price date on disk as data/adjust_prices.py sees it: the newest DATE among EQ rows of every bhavcopy file."""
    import pyarrow.parquet as pq
    newest = None
    for path in sorted(Path(bhavcopy_dir).glob("*.parquet")):
        t = pq.read_table(path, columns=["SERIES", "DATE"]).to_pandas()
        d = pd.to_datetime(t.loc[t["SERIES"] == "EQ", "DATE"]).max()
        if pd.notna(d) and (newest is None or d > newest):
            newest = d
    if newest is None:
        raise ValueError(f"no EQ bhavcopy rows in {bhavcopy_dir}")
    return pd.Timestamp(newest)


def _load_raw_delivery(directory: Path, symbols: set[str]) -> pd.DataFrame:
    """features.blocks.delivery.load_delivery, file by file, keeping only `symbols` (rows of other symbols never affect them)."""
    from features.blocks.delivery import DELIVERY_SERIES, _collapse_duplicate_observations, read_delivery_file
    if not Path(directory).is_dir():
        raise FileNotFoundError(f"delivery directory {directory} not found")
    frames = []
    for path in sorted(Path(directory).glob("*.parquet")):
        frame = read_delivery_file(path)
        frames.append(frame[frame["symbol"].isin(symbols)])
    if not frames:
        return pd.DataFrame(columns=["symbol", "series", "date", "deliv_qty", "deliv_per", "volume"])
    rows = pd.concat(frames, ignore_index=True).drop(columns="source_file")
    rows = rows[rows["series"] == DELIVERY_SERIES]
    rows = _collapse_duplicate_observations(rows)
    return rows.sort_values(["symbol", "date"]).reset_index(drop=True)


def _load_raw_fno(fno_dir: Path, ban_dir: Path, symbols: set[str]):
    """features.blocks.fno.load_fno_summaries and load_ban_lists over the full history, summarising only `symbols` (a symbol's summary
    row depends only on its own contracts). Returns (summaries by symbol, available F&O days, ban dates by symbol, available ban days)."""
    import pyarrow.parquet as pq
    from features.blocks import fno as fb
    if not Path(fno_dir).is_dir() or not Path(ban_dir).is_dir():
        raise FileNotFoundError(f"F&O directory {fno_dir} or ban directory {ban_dir} not found")
    frames, available = [], set()
    for path in fb._files_in_range(Path(fno_dir), None, None):
        day = pq.read_table(path, columns=fb.BHAV_COLUMNS).to_pandas()
        when = fb._embedded_date(day, path)
        if when is None:
            continue
        if when in available:
            raise ValueError(f"{path.name}: a second file carries {when.date()}; two files for one session")
        available.add(when)
        sub = day[day["SYMBOL"].isin(symbols)]
        if len(sub):
            summary = fb.summarise_fno_day(sub, when).reset_index()
            summary.insert(1, "date", when)
            frames.append(summary)
    summaries = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["symbol", "date", *fb.SUMMARY_COLUMNS])
    bans, ban_available = fb.load_ban_lists(directory=Path(ban_dir))
    return ({s: g for s, g in summaries.groupby("symbol", sort=False)}, available,
            {s: set(g["date"]) for s, g in bans.groupby("symbol", sort=False)}, ban_available)


def _price_panel(adjusted: pd.DataFrame) -> pd.DataFrame:
    """features.blocks.delivery.load_price_panel on an in-memory adjusted frame: {date, volume_adj_factor = ADJ_VOLUME / VOLUME}."""
    raw = adjusted[["DATE", "VOLUME", "ADJ_VOLUME"]].sort_values("DATE").reset_index(drop=True)
    panel = pd.DataFrame({"date": raw["DATE"]})
    panel["volume_adj_factor"] = raw["ADJ_VOLUME"] / raw["VOLUME"].where(raw["VOLUME"] > 0)
    return panel


class DerivedChecker:
    """The R20-13 rule for one verify run. A unit of features_delivery / features_fno whose only differences are FACTOR_DERIVED_COLUMNS
    is admitted iff ALL hold (any exception, missing input or empty result: not admitted, with the reason):
      a. the symbol has at least one NEW factor-bearing action (B < ex_date <= L), and every such action is a split or bonus;
      raw: the adjusted file's unadjusted columns over the history rows equal the snapshot's adjusted unit (rows, keys, digests);
      c. apply_backward_adjustment(raw, actions dated <= B) reproduces the snapshot adjusted unit exactly;
      f. apply_backward_adjustment(raw, every reached action) reproduces the current ADJ_ columns over the history rows exactly;
      d. the production feature code on raw inputs with the (c) factors gives exactly the snapshot digest of each differing column;
      e. the same with the (f) factors gives exactly the current digest.
    The factors always come from the rebuilds, never from the current ADJ_ columns."""

    def __init__(self, src: Sources, cutoff: pd.Timestamp, window: tuple[pd.Timestamp, pd.Timestamp] | None = None):
        """window: (B, L) from new_action_window; None: the rule admits nothing."""
        self.src, self.cutoff, self.window = src, cutoff, window
        self.late: dict[str, set] = {}      # listed corrections dated after the cutoff: (ex_date, action_type, factor) per symbol
        self.wanted: dict[str, set[str]] = {}
        self._adj_snap: dict | None = None
        self._raw: dict[str, object] = {}
        self._acts: dict[str, object] = {}
        self._repro: dict[str, tuple] = {}

    def want(self, name: str, key: str) -> None:
        self.wanted.setdefault(name, set()).add(key)

    def check(self, name: str, key: str, changed: list[str], old: dict, new: dict) -> tuple[bool, str]:
        try:
            return self._check(name, key, changed, old, new)
        except Exception as exc:  # never admits
            return False, f"not reproduced ({type(exc).__name__}: {exc})"

    # ---- inputs, each loaded once per run
    def adjusted_snapshot(self) -> dict:
        if self._adj_snap is None:
            self._adj_snap = json.loads((self.src.out_dir / "adjusted.json").read_text(encoding="utf-8"))["units"]
        return self._adj_snap

    def raw(self, name: str, key: str):
        if name not in self._raw:
            symbols = self.wanted.get(name, set()) | {key}
            if name == "features_delivery":
                rows = _load_raw_delivery(self.src.delivery_dir, symbols)
                self._raw[name] = {s: g for s, g in rows.groupby("symbol", sort=False)}
            else:
                self._raw[name] = _load_raw_fno(self.src.fno_bhavcopy_dir, self.src.fno_ban_dir, symbols)
        return self._raw[name]

    def _features(self, name: str, key: str, adjusted: pd.DataFrame) -> pd.DataFrame:
        panel = _price_panel(adjusted)
        if name == "features_delivery":
            from features.blocks.delivery import build_symbol_features
            return build_symbol_features(key, panel, self.raw(name, key).get(key))
        from features.blocks.fno import build_symbol_features
        summaries, days, bans, ban_ok = self.raw(name, key)
        return build_symbol_features(key, panel, summaries.get(key), days, bans.get(key, set()), ban_ok)

    def _actions(self, key: str):
        """(usable, ex, reached, new_reached) for the symbol, loaded once per run; None when it has no action file."""
        from data.adjust_prices import split_reached_actions
        if key not in self._acts:
            path = self.src.actions_dir / f"{key}.parquet"
            if not path.exists():
                self._acts[key] = None
            else:
                b, last = self.window
                acts = pd.read_parquet(path)
                usable = acts[acts["adjustment_factor"].notna()][["ex_date", "adjustment_factor", "action_type"]].sort_values("ex_date")
                ex = pd.to_datetime(usable["ex_date"], errors="coerce").dt.normalize()
                reached, _ = split_reached_actions(usable, last)
                # a listed correction dated after the cutoff is a new action whatever its date, so every check of one applies to it
                listed = self.late.get(key, set())
                late = pd.Series([(d, t, round(float(f), 12)) in listed and d <= last
                                  for d, t, f in zip(ex, usable["action_type"], usable["adjustment_factor"])], index=usable.index, dtype=bool)
                new_reached = usable[(_is_new(usable["ex_date"], b, last) | late).to_numpy(dtype=bool)]
                self._acts[key] = (usable, ex, reached, new_reached)
        return self._acts[key]

    def _reproduce(self, key: str) -> tuple[bool, str, dict]:
        """The shared (raw), (c) and (f) checks on the symbol's adjusted file and action file, once per symbol per run. The factors come
        from apply_backward_adjustment over the raw columns and the action rows, never from the current ADJ_ columns."""
        if key not in self._repro:
            self._repro[key] = self._reproduce_once(key)
        return self._repro[key]

    def _reproduce_once(self, key: str) -> tuple[bool, str, dict]:
        from data.adjust_prices import apply_backward_adjustment
        src, cutoff = self.src, self.cutoff
        b, _ = self.window
        usable, ex, reached, new_reached = self._actions(key)
        desc = "; ".join(f"{pd.Timestamp(r.ex_date).date()} {r.action_type} factor={r.adjustment_factor}" for r in new_reached.itertuples())
        snap = self.adjusted_snapshot().get(key)
        if snap is None:
            return False, "no adjusted unit in the snapshot", {}
        adjusted = pd.read_parquet(src.adjusted_dir / f"{key}.parquet")
        adj_cols = adjusted_columns()
        raw_cols = [c for c in adjusted.columns if c not in adj_cols]
        now = _digest_frame(*_history(adjusted, cutoff))
        if now["rows"] != snap["rows"] or now["keys"] != snap["keys"] or set(now["columns"]) != set(snap["columns"]) \
                or any(now["columns"][c] != snap["columns"][c] for c in raw_cols):
            return False, "(raw) the adjusted file's unadjusted history differs from the snapshot", {}
        prices = adjusted[raw_cols]
        before = apply_backward_adjustment(prices, usable[(ex.notna() & (ex <= b) & ~usable.index.isin(new_reached.index)).to_numpy(dtype=bool)])
        if _digest_frame(*_history(before, cutoff)) != {k: snap[k] for k in ("rows", "columns", "keys")}:
            return False, "(c) without the new action(s) the adjusted history does not reproduce the snapshot", {}
        after = apply_backward_adjustment(prices, reached)
        rebuilt = _digest_frame(*_history(after, cutoff))
        if any(rebuilt["columns"].get(c) != now["columns"].get(c) for c in adj_cols):
            return False, "(f) the current adjusted columns do not equal the rebuild with every reached action", {}
        return True, desc, {"before": before, "after": after, "desc": desc}

    def check_adjusted(self, key: str) -> tuple[bool, str]:
        """The new-action allowance for an `adjusted` unit: the symbol needs a new factor-bearing action and (raw), (c), (f) must hold.
        No F&O or delivery input is needed. Any exception or missing input: not admitted, with the reason."""
        try:
            if self.window is None:
                return False, "not checked: no valid B / L for the new-action rule"
            b, last = self.window
            acts = self._actions(key)
            if acts is None:
                return False, "no corporate-actions file"
            if acts[3].empty:
                return False, f"(a) no factor-bearing action with ex-date after {b.date()} (B) and on or before {last.date()} (L)"
            ok, why, _ = self._reproduce(key)
            return ok, why
        except Exception as exc:  # never admits
            return False, f"not reproduced ({type(exc).__name__}: {exc})"

    # ---- the checks
    def _check(self, name, key, changed, old, new) -> tuple[bool, str]:
        src, cutoff = self.src, self.cutoff
        if self.window is None:
            return False, "not checked: no valid B / L for the new-action rule"
        b, last = self.window
        needed = {"bhavcopy_dir": src.bhavcopy_dir,
                  **({"delivery_dir": src.delivery_dir} if name == "features_delivery"
                     else {"fno_bhavcopy_dir": src.fno_bhavcopy_dir, "fno_ban_dir": src.fno_ban_dir})}
        missing = [k for k, v in needed.items() if v is None]
        if missing:
            return False, f"raw inputs not configured ({missing})"
        acts = self._actions(key)
        if acts is None:
            return False, "no corporate-actions file"
        usable, ex, reached, new_reached = acts
        # a
        if new_reached.empty:
            return False, f"(a) no factor-bearing action with ex-date after {b.date()} (B) and on or before {last.date()} (L)"
        types = new_reached["action_type"].astype(str).str.strip().str.lower()
        if not types.isin(QUALIFYING_TYPES).all():
            return False, f"(a) a new factor action is not a split or bonus: {sorted(set(types) - QUALIFYING_TYPES)}"
        ok, why, ctx = self._reproduce(key)
        if not ok:
            return False, why
        before, after, desc = ctx["before"], ctx["after"], ctx["desc"]
        # d, e
        for side, frame, unit in (("d", before, old), ("e", after, new)):
            features = self._features(name, key, frame)
            hist, col = _history(features, cutoff)
            if col is None or not len(hist):
                return False, f"({side}) the rebuilt features have no history rows"
            got = _digest_frame(hist, col, columns=changed)
            if got["rows"] != unit["rows"] or got["keys"] != unit["keys"]:
                return False, f"({side}) the rebuilt features have different rows"
            bad = [c for c in changed if got["columns"][c] != unit["columns"][c]]
            if bad:
                what = "snapshot" if side == "d" else "current"
                return False, f"({side}) column(s) {bad} rebuilt from raw inputs do not equal the {what} digest"
        return True, (f"factor-derived column(s) {changed} reproduced exactly from raw inputs, both without and with "
                      f"the new action(s): {desc}")


def verify(src: Sources, only: list[str] | None = None, skip_db: bool = False, expected: dict | None = None,
           fills: dict | None = None, exempt: list[str] | None = None, reparse: dict | None = None) -> Report:
    """Recompute and compare. Fails if the index is missing, if any indexed dataset has no snapshot file or cannot be
    enumerated now, or if a dataset exists now that the index does not list. indicators may only be absent when the index says
    it was skipped AND skip_db is set."""
    report = Report()
    if skip_db:
        src = dataclasses.replace(src, indicator_reader=None)
    index_path = src.out_dir / f"{INDEX_NAME}.json"
    if not index_path.exists():
        report.failures.append(f"no snapshot index at {index_path}; run `snapshot` first")
        return report
    index = json.loads(index_path.read_text(encoding="utf-8"))
    indexed, skipped = set(index["datasets"]), set(index.get("skipped", []))
    now_names = set(dataset_names(src))
    names = sorted(indexed | now_names)
    if only:
        names = [n for n in names if n in only]
    for n in names:
        if n in now_names and n not in indexed:
            hint = " (snapshot skipped indicators; verify with --skip-db)" if n == "indicators" and n in skipped else ""
            report.failures.append(f"{n}: exists now but is not in the snapshot index{hint}")
        elif n in indexed and n not in now_names:
            hint = " (verify was run with --skip-db but the snapshot includes indicators)" if n == "indicators" else ""
            report.failures.append(f"{n}: in the snapshot index but cannot be enumerated now (missing directory or reader){hint}")
        elif n in indexed and not (src.out_dir / f"{n}.json").exists():
            report.failures.append(f"{n}: snapshot file {n}.json is missing")
    exempt_ok: set[str] = set()
    for n in exempt or []:
        if not n.startswith("features_"):
            report.failures.append(f"--exempt-dataset {n}: only per-symbol features_* datasets can be exempted")
        elif n not in indexed:
            report.failures.append(f"--exempt-dataset {n}: not in the snapshot index")
        else:
            exempt_ok.add(n)
    report.exempt = sorted(exempt_ok)
    fills_by_ds: dict[str, dict] = {}
    if fills is not None:
        if fills["history_cutoff"] != index["cutoff"]:
            report.failures.append(f"expected-fills history_cutoff {fills['history_cutoff']} differs from the snapshot cutoff {index['cutoff']}")
            return report
        for f in fills["fills"]:
            if f["dataset"] not in indexed or f["dataset"] not in names:
                report.failures.append(f"expected-fills dataset {f['dataset']} is not in the snapshot or is not being verified")
            else:
                fills_by_ds[f["dataset"]] = f
    adj_cols = adjusted_columns()
    window, why, wrong = new_action_window(index, src)
    if window is None:
        new_actions: set[str] = set()
        candidates = _post_cutoff_factor_symbols(src.actions_dir, pd.Timestamp(index["cutoff"]))
        if wrong:
            report.failures.append(f"new-action rule: the last price date window B..L is wrong ({why}); no action counted as new")
        elif candidates:
            report.failures.append(f"new-action rule: the last price date window B..L cannot be established ({why}); no action "
                                   f"counted as new, {len(candidates)} symbol(s) with a "
                                   f"post-cutoff factor action ({', '.join(sorted(candidates)[:5])}) get no allowance")
    else:
        new_actions = new_action_symbols(src.actions_dir, *window)
    by_symbol: dict[str, list[dict]] = {}
    approved_adj: set[str] = set()
    late: dict[str, set] = {}
    if expected is not None:
        if expected["history_cutoff"] != index["cutoff"]:
            report.failures.append(f"expected-changes history_cutoff {expected['history_cutoff']} differs from the snapshot cutoff {index['cutoff']}")
            return report
        if "corporate_actions" not in names:
            report.failures.append("expected-changes given but corporate_actions is not being verified")
            return report
        for e in expected["actions"]:
            by_symbol.setdefault(e["symbol"], []).append(e)
            if e["adjustment_factor"] is None:
                continue
            if e["ex_date"] <= pd.Timestamp(index["cutoff"]):
                approved_adj.add(e["symbol"])               # history rows: the owner-approved ADJ_* allowance
            else:                                           # GUARD-LATE-ROW: no allowance, it must be reproduced
                late.setdefault(e["symbol"], set()).add((e["ex_date"], e["action_type"], e["adjustment_factor"]))
    reparse_by_sym: dict[str, list] = {}
    rp: frozenset[str] = frozenset()
    if reparse is not None:
        if reparse["history_cutoff"] != index["cutoff"]:
            report.failures.append(f"expected-reparse history_cutoff {reparse['history_cutoff']} differs from the snapshot cutoff {index['cutoff']}")
            return report
        if "corporate_actions" not in names:
            report.failures.append("expected-reparse given but corporate_actions is not being verified")
            return report
        reparse_by_sym, rp = _reparse_symbols(src.actions_dir, reparse, pd.Timestamp(index["cutoff"]), report)
    checker = DerivedChecker(src, pd.Timestamp(index["cutoff"]), window)
    checker.late = late
    new_actions = set(new_actions) | set(late)
    for name in names:
        path = src.out_dir / f"{name}.json"
        if name not in indexed or name not in now_names or not path.exists() or name in exempt_ok:
            continue
        snap = json.loads(path.read_text(encoding="utf-8"))
        cutoff = snap["cutoff"]
        status_symbols = {k: u.get("status_symbols", []) for k, u in snap["units"].items()} if name == "universe" else None
        try:
            now = compute_units(name, src, cutoff, status_symbols)
        except Exception as exc:  # a dataset that cannot be recomputed is a failure, never a skip
            report.failures.append(f"{name}: cannot recompute ({type(exc).__name__}: {exc})")
            continue
        if name in FACTOR_DERIVED_COLUMNS:
            for key in sorted(set(snap["units"]) & set(now)):
                if key not in rp and _only_derived_changed(name, snap["units"][key], now[key]):
                    checker.want(name, key)
        skip: set[str] = set()
        if name == "corporate_actions":
            for sym in sorted(set(by_symbol) | rp):
                entries, rp_entries = by_symbol.get(sym, []), reparse_by_sym.get(sym, []) if sym in rp else []
                skip.add(sym)
                if sym not in now:
                    what = "expected actions" if entries else "an approved reparse"
                    report.failures.append(f"corporate_actions:{sym}: {what} given but the symbol has no corporate-actions unit now")
                    continue
                nfail = len(report.failures)
                remainder = _remove_expected(src.actions_dir / f"{sym}.parquet", pd.Timestamp(cutoff), entries, report, rp_entries)
                if len(report.failures) > nfail:
                    continue
                _compare_units(name, sym, snap["units"].get(sym), remainder, new_actions, adj_cols, report)
                if len(report.failures) > nfail:
                    if rp_entries:
                        report.failures[nfail:] = [f"{f} (after restoring the owner-approved reparse rows)" for f in report.failures[nfail:]]
                    continue
                parts = []
                if entries:
                    parts.append(f"{len(entries)} owner-approved action(s) added: " + "; ".join(_describe(e) for e in entries))
                if rp_entries:
                    parts.append(f"{len(rp_entries)} owner-approved reparse row(s): "
                                 + "; ".join(_describe_reparse(e) for e in rp_entries))
                report.allow("owner-approved" if entries else REPARSE, f"corporate_actions:{sym}: " + " | ".join(parts))
                if entries and rp_entries:
                    report.kinds[REPARSE] += 1
        for key in sorted(set(snap["units"]) | set(now)):
            if key in skip:
                continue
            if name in fills_by_ds:
                _compare_late_fill(name, key, snap["units"].get(key), now.get(key),
                                   src.features_dir / name[len("features_"):] / f"{key}.parquet", cutoff, fills_by_ds[name],
                                   adj_cols, report, reparse=rp, derived=checker)
            else:
                _compare_units(name, key, snap["units"].get(key), now.get(key), new_actions, adj_cols, report, approved_adj,
                               reparse=rp, derived=checker)
        logger.info("verified {} against snapshot (cutoff {})", name, cutoff)
    return report


# ----------------------------------------------------------------------------------------------- CLI
def main(argv=None, sources: Sources | None = None) -> int:
    parser = argparse.ArgumentParser(description="Snapshot and verify history (rows dated <= cutoff).")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("--cutoff", default=DEFAULT_CUTOFF)
    s.add_argument("--skip-db", action="store_true", help="do not snapshot the Postgres indicators table (recorded in the index)")
    s.add_argument("--force", action="store_true", help="overwrite an existing snapshot (re-baselines history; use deliberately)")
    v = sub.add_parser("verify")
    v.add_argument("--only", nargs="*", help="dataset names to verify (default: every indexed dataset)")
    v.add_argument("--skip-db", action="store_true", help="valid only if the snapshot was also made with --skip-db")
    v.add_argument("--expected-changes", metavar="PATH", help="JSON of owner-approved corporate actions added before the cutoff")
    v.add_argument("--expected-fills", metavar="PATH", help="JSON of owner-approved late fills of per-symbol feature datasets")
    v.add_argument("--expected-reparse", metavar="PATH",
                   help="JSON of owner-approved re-parsed corporate-action rows (scripts.apply_corp_action_reparse build-approved)")
    v.add_argument("--exempt-dataset", action="append", default=[], metavar="NAME",
                   help="features_* dataset not verified in this run (one-time owner exemption; repeatable)")
    args = parser.parse_args(argv)

    src = sources if sources is not None else default_sources(skip_db=getattr(args, "skip_db", False))
    if args.command == "snapshot":
        try:
            snapshot(args.cutoff, src, force=args.force)
        except (FileExistsError, ValueError) as exc:
            logger.error("{}", exc)
            return 1
        return 0

    expected = None
    if args.expected_changes:
        try:
            expected = load_expected(args.expected_changes)
        except ValueError as exc:
            logger.error("FAIL {}", exc)
            logger.error("history guard FAILED: expected-changes file rejected, nothing verified")
            return 1
    fills = None
    if args.expected_fills:
        try:
            fills = load_fills(args.expected_fills)
        except ValueError as exc:
            logger.error("FAIL {}", exc)
            logger.error("history guard FAILED: expected-fills file rejected, nothing verified")
            return 1
    reparse = None
    if args.expected_reparse:
        try:
            reparse = load_reparse(args.expected_reparse)
        except ValueError as exc:
            logger.error("FAIL {}", exc)
            logger.error("history guard FAILED: expected-reparse file rejected, nothing verified")
            return 1
    bad_exempt = [n for n in args.exempt_dataset if not n.startswith("features_")]
    if bad_exempt:
        logger.error("FAIL --exempt-dataset accepts only features_* datasets, got {}", bad_exempt)
        logger.error("history guard FAILED: exemption rejected, nothing verified")
        return 1
    report = verify(src, args.only, skip_db=args.skip_db, expected=expected, fills=fills, exempt=args.exempt_dataset, reparse=reparse)
    for note in report.notes:
        logger.warning("{}", note)
    for name in report.exempt:
        logger.warning("EXEMPT {}: not verified in this run (owner-approved one-time exemption)", name)
    for line in report.allowed:
        logger.warning("ALLOWED {}", line)
    for line in report.failures:
        logger.error("FAIL {}", line)
    logger.info("ALLOWED counts: new-action adjusted={} empty-column type={} owner-approved={} late fill={} "
                "owner-approved reparse={} reparse (derived)={} new-action derived (reproduced)={}",
                report.kinds["new-action adjusted"], report.kinds["empty-column type"], report.kinds["owner-approved"],
                report.kinds["owner-approved late fill"], report.kinds[REPARSE], report.kinds[REPARSE_DERIVED], report.kinds[NEW_DERIVED])
    logger.info("exempt datasets={}", len(report.exempt))
    if report.failures:
        logger.error("history guard FAILED: {} difference(s), {} allowed", len(report.failures), len(report.allowed))
        return 1
    logger.success("history guard passed: history unchanged ({} allowed)", len(report.allowed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
