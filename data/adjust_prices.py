"""
Stage 4 (part 2) — apply corporate action adjustments to bhavcopy prices.

Reads the corporate action log (data/raw/corporate_actions/*.parquet) and
the raw bhavcopy series, produces backward-adjusted prices: today's price
stays real, history is scaled to match it.

Only bonus and split actions carry an adjustment_factor (set by
corporate_action_parser.py). Dividends never adjust price — see that
module's docstring for why. Any action with parse_confidence in
('failed', 'low') has adjustment_factor=None and is skipped here too —
this engine will never adjust on an uncertain parse.

Output: data/processed/adjusted/{SYMBOL}.parquet — one file per symbol,
full adjusted history, ready for feature engineering.

R20-13 (owner order G, 2026-12-08): an action whose ex-date is after the last
price date on disk (the newest DATE in the whole loaded EQ panel, not the
symbol's own last bar) is NOT applied until that date is reached; the next run
after it is reached applies it with no other step. An action with no ex-date
(NaT) is never applied, as before. Both are logged.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import BHAVCOPY_DIR, PROJECT_ROOT
from data import incremental as inc
from data.ingest_common import write_parquet_atomic, get_logger

ACTIONS_DIR = PROJECT_ROOT / "data" / "raw" / "corporate_actions"
OUTPUT_DIR = PROJECT_ROOT / "data" / "processed" / "adjusted"
LOG_DIR = PROJECT_ROOT / "logs"

PRICE_COLS = ["OPEN", "HIGH", "LOW", "CLOSE", "LAST", "PREV_CLOSE"]
VOLUME_COLS = ["VOLUME"]

MAX_UNEXPLAINED_MOVE = 0.20   # matches the invariant test's band


def load_all_bhavcopy() -> pd.DataFrame:
    """
    Single pass over bhavcopy, once — not per symbol. The previous version
    re-scanned all 7,875 files for every symbol individually (40M+ file
    reads, 50+ hours). This reads the archive exactly once into memory,
    matching the pattern build_universe.py already uses correctly.
    """
    frames = []
    for f in sorted(BHAVCOPY_DIR.glob("*.parquet")):
        df = pd.read_parquet(f, columns=["SYMBOL", "SERIES", "DATE", *PRICE_COLS, *VOLUME_COLS])
        frames.append(df[df["SERIES"] == "EQ"])
    return pd.concat(frames, ignore_index=True).sort_values(["SYMBOL", "DATE"])


def load_symbol_actions(symbol: str) -> pd.DataFrame:
    """Only actions with a usable adjustment_factor — everything else is
    excluded here by construction, never silently zero-filled or guessed."""
    path = ACTIONS_DIR / f"{symbol}.parquet"
    if not path.exists():
        return pd.DataFrame(columns=["ex_date", "adjustment_factor", "action_type"])

    df = pd.read_parquet(path)
    usable = df[df["adjustment_factor"].notna()].copy()
    return usable[["ex_date", "adjustment_factor", "action_type"]].sort_values("ex_date")


def split_reached_actions(actions: pd.DataFrame, last_date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(applied, skipped): an action is applied iff its ex-date, as a calendar day, is on or before `last_date`. The ex-date is
    parsed only for this comparison (strings and times of day are accepted); the rows themselves are returned unchanged, so the
    adjustment for every reached action is exactly what it was before R20-13. NaT or unparseable ex-dates are skipped."""
    ex = pd.to_datetime(actions["ex_date"], errors="coerce")
    reached = (ex.notna() & (ex.dt.normalize() <= pd.Timestamp(last_date).normalize())).to_numpy(dtype=bool)
    return actions[reached], actions[~reached]


def _describe_skipped(symbol: str, action) -> str:
    ex = pd.to_datetime(action["ex_date"], errors="coerce")
    when = "no ex-date (NaT)" if pd.isna(ex) else f"ex {ex.date()}"
    return f"{symbol}: {when} {action['action_type']} factor={action['adjustment_factor']} not applied"


def apply_backward_adjustment(
    prices: pd.DataFrame, actions: pd.DataFrame
) -> pd.DataFrame:
    """
    Standard backward adjustment: for each action, every row dated strictly
    BEFORE the ex-date gets multiplied by that action's factor. Applied in
    chronological order so multiple actions compound correctly — a stock
    with two bonuses in its history gets both applied to the years before
    both, one bonus applied to the year between them, matching how
    cumulative adjustment is supposed to work.
    """
    adjusted = prices.copy()
    adjusted["ADJ_CLOSE"] = adjusted["CLOSE"].astype(float)
    for col in PRICE_COLS:
        adjusted[f"ADJ_{col}"] = adjusted[col].astype(float)
    adjusted["ADJ_VOLUME"] = adjusted["VOLUME"].astype(float)
    adjusted["ADJUSTMENT_APPLIED"] = False

    for _, action in actions.iterrows():
        ex_date = action["ex_date"]
        factor = action["adjustment_factor"]

        before_mask = adjusted["DATE"] < ex_date
        for col in PRICE_COLS:
            adjusted.loc[before_mask, f"ADJ_{col}"] *= factor
        # Volume moves inverse to price — more shares outstanding after a
        # bonus/split means the same rupee turnover is more shares traded.
        adjusted.loc[before_mask, "ADJ_VOLUME"] /= factor
        adjusted.loc[before_mask, "ADJUSTMENT_APPLIED"] = True

    return adjusted


def validate_adjustment(symbol: str, adjusted: pd.DataFrame) -> list[str]:
    """
    Runs the SAME check test_corporate_actions.py defines as the contract:
    no adjusted daily return may exceed the band without a matching action
    record. Since actions ARE already applied here, this is really checking
    for actions we don't have data for — an unadjusted bonus we never saw.
    """
    problems = []
    returns = adjusted["ADJ_CLOSE"].pct_change()
    suspicious = adjusted[returns.abs() > MAX_UNEXPLAINED_MOVE]

    for _, row in suspicious.iterrows():
        if not row["ADJUSTMENT_APPLIED"]:
            problems.append(
                f"{symbol} {row['DATE'].date()}: unexplained "
                f"{returns.loc[row.name]:.1%} move, no action record covers it"
            )
    return problems


def process_symbol(symbol: str, panel: pd.DataFrame, logger, last_date=None) -> dict:
    """last_date: the last price date on disk (main() passes the whole panel's newest DATE). None: the newest DATE of `panel`."""
    prices = panel[panel["SYMBOL"] == symbol].reset_index(drop=True)
    if prices.empty:
        return {"symbol": symbol, "status": "no_price_data"}

    if last_date is None:
        last_date = panel["DATE"].max()
    actions, skipped = split_reached_actions(load_symbol_actions(symbol), last_date)
    for _, action in skipped.iterrows():
        logger.info(f"future-dated action skipped (last price date {pd.Timestamp(last_date).date()}): "
                    f"{_describe_skipped(symbol, action)}")
    adjusted = apply_backward_adjustment(prices, actions)

    problems = validate_adjustment(symbol, adjusted)
    if problems:
        for p in problems:
            logger.warning(p)

    out_path = OUTPUT_DIR / f"{symbol}.parquet"
    write_parquet_atomic(adjusted, out_path)

    return {
        "symbol": symbol,
        "status": "ok",
        "rows": len(adjusted),
        "actions_applied": len(actions),
        "actions_skipped": [_describe_skipped(symbol, a) for _, a in skipped.iterrows()],
        "unexplained_moves": len(problems),
    }


RAW_COLS = ["SYMBOL", "SERIES", "DATE", *PRICE_COLS, *VOLUME_COLS]


def load_day_bhavcopy(day) -> pd.DataFrame:
    """D's EQ rows only: one file."""
    f = BHAVCOPY_DIR / f"{pd.Timestamp(day).date().isoformat()}.parquet"
    df = pd.read_parquet(f, columns=RAW_COLS)
    return df[df["SERIES"] == "EQ"]


def load_symbols_bhavcopy(symbols: set[str]) -> pd.DataFrame:
    """The full raw history of a few symbols in ONE pass over the archive (the slow fallback; only for symbols that have no usable adjusted file)."""
    frames = []
    for f in sorted(BHAVCOPY_DIR.glob("*.parquet")):
        df = pd.read_parquet(f, columns=RAW_COLS)
        frames.append(df[(df["SERIES"] == "EQ") & df["SYMBOL"].isin(symbols)])
    return pd.concat(frames, ignore_index=True).sort_values(["SYMBOL", "DATE"]) if frames else pd.DataFrame(columns=RAW_COLS)


def _adjusted_columns() -> list[str]:
    return [*RAW_COLS, "ADJ_CLOSE", *[f"ADJ_{c}" for c in PRICE_COLS if c != "CLOSE"], "ADJ_VOLUME", "ADJUSTMENT_APPLIED"]       # the order apply_backward_adjustment produces


def _state(dates) -> list:
    """[row count, last date] of a file's DATE column; [0, None] for no file."""
    return [len(dates), pd.Timestamp(dates.max()).date().isoformat()] if len(dates) else [0, None]


def _file_dates(path: Path):
    try:
        return pd.read_parquet(path, columns=["DATE"])["DATE"] if path.exists() else pd.Series(dtype="datetime64[ns]")
    except (KeyError, ValueError, OSError):
        return None                                                      # unreadable: matches no record


def incremental_update(day, changed: frozenset[str], logger) -> dict:
    """R26c: the daily path. For every symbol with an action file: D's row is appended to its existing adjusted file (unchanged symbols), or the history is
    recomputed IN FULL (symbols whose corporate actions changed, symbols with an action that became reached since their last row, and any symbol whose
    preconditions fail: no record of the file, a file that differs from the recorded rows and last date, a different schema). A file that ends before the
    previous session is normal (delisted or suspended) when it matches the record; with no D row and no action reached on D it is left untouched. The recomputation reads the raw columns the adjusted file already keeps
    (they ARE the bhavcopy rows), so it equals a full rebuild without re-reading the archive. A watermark that is not the previous session means a gap: every
    symbol takes the full path from the archive. Returns counts for the report."""
    day = pd.Timestamp(day).normalize()
    prev = inc.previous_session(BHAVCOPY_DIR, day)
    ok, why = inc.check_watermark(OUTPUT_DIR, day, prev)
    symbols = [f.stem for f in sorted(ACTIONS_DIR.glob("*.parquet"))]
    today = load_day_bhavcopy(day).set_index("SYMBOL")
    cols = _adjusted_columns()
    result = {"appended": 0, "full": 0, "untouched": 0, "reasons": {}}
    record = inc.read_rows(OUTPUT_DIR)
    states: dict[str, list] = {}
    trusted: set[str] = set()
    need_archive: set[str] = set()
    pending: dict[str, pd.DataFrame] = {}
    for symbol in symbols:
        reason = None
        existing = None
        path = OUTPUT_DIR / f"{symbol}.parquet"
        dates = _file_dates(path)
        # the file as recorded, or as recorded plus a D row an earlier attempt of this day already wrote
        if ok and dates is not None and record.get(symbol) in (_state(dates), _state(dates[dates < day])):
            trusted.add(symbol)
        if not ok:
            reason = why
        elif symbol in changed:
            reason = "its corporate actions changed"
        elif symbol not in record:
            reason = "no record of the file's rows"
        elif symbol not in trusted:
            reason = "the adjusted file differs from the recorded rows"
        elif not path.exists():
            if symbol in today.index:
                reason = "no adjusted file yet"
            else:
                result["untouched"] += 1                                      # never traded: nothing to build
                states[symbol] = record[symbol]
                continue
        if reason is None:
            existing = pd.read_parquet(path)
            if list(existing.columns) != cols:
                reason = "the adjusted file's columns differ"
            else:
                existing = existing[existing["DATE"] < day]                    # a rerun: D is re-derived, never added twice
        if reason is None:
            actions = load_symbol_actions(symbol)
            ex = pd.to_datetime(actions["ex_date"], errors="coerce")
            # A D row joins the history, so look back to the symbol's last row; without one, only what D itself newly reaches
            since = existing["DATE"].max() if symbol in today.index and len(existing) else pd.Timestamp(prev)
            newly = ex.notna() & (ex.dt.normalize() > since) & (ex.dt.normalize() <= day)
            if newly.any():
                reason = ("an action became reached on this day" if since == pd.Timestamp(prev)
                          else "an action became reached since the symbol's last row")
        if reason is not None:
            inc.log_fallback("adjust_prices", symbol, reason)
            result["reasons"][symbol] = reason
            raw = None
            if symbol in trusted and path.exists():
                try:
                    raw = pd.read_parquet(path, columns=RAW_COLS)
                except (KeyError, ValueError, OSError):
                    raw = None
                if raw is not None:
                    raw = None if raw.empty or raw["DATE"].duplicated().any() else raw[raw["DATE"] < day]
            if raw is not None:
                pending[symbol] = raw
            else:
                need_archive.add(symbol)
            continue
        if symbol not in today.index:
            result["untouched"] += 1                                          # no D row for this symbol: a full rebuild has none either
            states[symbol] = record[symbol]
            continue
        row = today.loc[[symbol]].reset_index()
        new = row.copy()
        new["ADJ_CLOSE"] = new["CLOSE"].astype(float)
        for c in PRICE_COLS:
            new[f"ADJ_{c}"] = new[c].astype(float)
        new["ADJ_VOLUME"] = new["VOLUME"].astype(float)
        new["ADJUSTMENT_APPLIED"] = False
        new = new[cols]
        if len(existing):
            prior = float(existing["ADJ_CLOSE"].iloc[-1])
            move = new["ADJ_CLOSE"].iloc[0] / prior - 1 if prior else float("nan")
            if abs(move) > MAX_UNEXPLAINED_MOVE:
                logger.warning(f"{symbol} {day.date()}: unexplained {move:.1%} move, no action record covers it")
        out = pd.concat([existing, new], ignore_index=True).astype(existing.dtypes.to_dict() if len(existing) else new.dtypes.to_dict())
        write_parquet_atomic(out, path)
        states[symbol] = _state(out["DATE"])
        result["appended"] += 1
    archive = load_symbols_bhavcopy(need_archive) if need_archive else pd.DataFrame(columns=RAW_COLS)
    for symbol in sorted(set(pending) | need_archive):
        raw = pending.get(symbol)
        if raw is None:
            raw = archive[(archive["SYMBOL"] == symbol) & (archive["DATE"] <= day)]
        if symbol in today.index and not (raw["DATE"] == day).any():
            raw = pd.concat([raw, today.loc[[symbol]].reset_index()[RAW_COLS]], ignore_index=True)
        raw = raw.sort_values("DATE").reset_index(drop=True)
        if raw.empty:
            states[symbol] = _state(_file_dates(OUTPUT_DIR / f"{symbol}.parquet"))
            continue
        actions, _ = split_reached_actions(load_symbol_actions(symbol), day)
        adjusted = apply_backward_adjustment(raw, actions)
        for p in validate_adjustment(symbol, adjusted):
            logger.warning(p)
        write_parquet_atomic(adjusted, OUTPUT_DIR / f"{symbol}.parquet")
        states[symbol] = _state(adjusted["DATE"])
        result["full"] += 1
    inc.write_rows(OUTPUT_DIR, states)                                        # before the watermark: the watermark is what vouches for it
    inc.write_watermark(OUTPUT_DIR, day)
    return result


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Backward-adjusted prices. Default: the full rebuild (the weekly path).")
    ap.add_argument("--incremental", action="store_true", help="R26c daily path: append --day, recompute only the changed symbols in full")
    ap.add_argument("--day", help="YYYY-MM-DD (with --incremental)")
    ap.add_argument("--changed-file", help="JSON from the daily job: the symbols whose corporate actions changed (with --incremental)")
    args = ap.parse_args([] if argv is None else argv)      # main() with no argument is the full rebuild, whatever the caller's argv
    logger = get_logger("price_adjustment", LOG_DIR)
    if args.incremental:
        if not args.day or not args.changed_file:
            ap.error("--incremental needs --day and --changed-file")
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        changed = inc.read_changed_file(Path(args.changed_file), args.day)
        r = incremental_update(args.day, changed, logger)
        # The later steps compute D from a recent window, so they must hear of every history this step rebuilt (a split reached on D, for one)
        inc.write_changed_file(Path(args.changed_file), args.day, changed | set(r["reasons"]))
        logger.info(f"incremental adjust_prices {args.day}: appended {r['appended']}, full {r['full']}, no row today {r['untouched']}")
        return
    logger = get_logger("price_adjustment", LOG_DIR)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    action_files = sorted(ACTIONS_DIR.glob("*.parquet"))
    symbols = [f.stem for f in action_files]
    logger.info(f"Processing {len(symbols)} symbols with action data")

    logger.info("Loading full bhavcopy panel (one pass)...")
    panel = load_all_bhavcopy()
    logger.info(f"Loaded {len(panel):,} rows, {panel['SYMBOL'].nunique():,} symbols")
    last_date = panel["DATE"].max()   # the market's last price date: once per run, never a symbol's own last bar
    logger.info(f"Last price date on disk: {pd.Timestamp(last_date).date()}; actions dated after it are not applied")

    total_unexplained = 0
    total_skipped = 0
    for i, symbol in enumerate(symbols, 1):
        result = process_symbol(symbol, panel, logger, last_date=last_date)
        if result["status"] == "ok":
            total_unexplained += result["unexplained_moves"]
            total_skipped += len(result["actions_skipped"])
        if i % 100 == 0:
            logger.info(f"[{i}/{len(symbols)}] unexplained_moves so far: {total_unexplained}")

    inc.write_rows(OUTPUT_DIR, {s: _state(_file_dates(OUTPUT_DIR / f"{s}.parquet")) for s in symbols})
    inc.write_watermark(OUTPUT_DIR, last_date)                    # R26c: the output is complete through the market's last price date
    logger.info(f"{total_skipped} future-dated (or undated) action(s) not applied this run")
    logger.info(f"Complete. Total unexplained moves across universe: {total_unexplained}")
    if total_unexplained > 0:
        logger.warning(
            f"{total_unexplained} price moves exceed the {MAX_UNEXPLAINED_MOVE:.0%} "
            f"band with no covering action record. These are either actions "
            f"the ingester missed (demerger/scheme-of-arrangement cases we "
            f"already know are unparseable) or genuine large moves — each "
            f"needs a manual look before SSL pretraining touches this data."
        )


if __name__ == "__main__":
    main(sys.argv[1:])