"""
features/blocks/circuits.py

Stage 10 — circuit limits, per symbol per session. Two blocks, each with its own shared missing flag (their availability differs
by ten years, exactly as FII and DII flows do; one shared flag would mark the deep series missing wherever the shallow one is):

  BAND   price_band_pct        the price band in force on that session, in percent (2, 5, 10, 20, 40); NaN for "No Band"
         is_no_band            1.0 if the security is listed with no static band, 0.0 if it has one, NaN if unknown
         band_is_inferred      0.0 for a band read from NSE's file, 1.0 for one inferred (see below), NaN if unknown
         is_missing_circuit_band
  HITS   hit_upper_circuit     1.0 if the stock touched its upper price band that session, else 0.0
         hit_lower_circuit     likewise for the lower band; a stock can hit both
         is_missing_circuit_hits

Band. The price band in force on session t is the one in the sec_list file dated the PREVIOUS SESSION (published the evening before).
Measured 2026-09-24 on 7,045 real hits in 60 sampled sessions: the band that reproduces each hit's limit price agrees with the
previous session's file 97.2% of the time and with the same-day file 92.8%. Band limits are floor-to-tick for the upper band and
ceil for the lower. Bands change often (the 5% bucket ranged from 295 to 704 securities across 28 sampled dates), so a band is only
meaningful for its own date: never apply today's band to history. sec_list starts 2019-12-30; before that a band exists only if an
inference method has been measured against 2020+ truth and is passed in (`inferred`); otherwise it is NaN and flagged.
A symbol absent from the previous session's file, a missing file, or the first session gives NaN + flag: nothing is carried
forward from an older file.

Hits. The bh file dated t (the PR zip's list of securities that hit their price bands during the day) is public the evening of t
(PR zips carried real same-day timestamps of 16:35-17:45 IST from 2020; earlier stamps were rewritten in 2023, so for 2010-2019
publication before the 19:00 run is an assumption, not a measurement). A published list that does not name the stock is a real 0;
a session with no published list (before 2010-01-04, or a failed day) is NaN + flag, never 0.

Circuit-band feature semantics for a "No Band" security: its only price limits are dynamic ones NSE does not publish in this file,
so price_band_pct is NaN and is_no_band is 1.0, a KNOWN state (the flag stays False).

No-band marks from 3 August 2026 (owner, 2026-12-23, forward amendment 6). From the first day of NSE's closing auction the bh file marks many
no-band stocks that had hardly moved (that the marks come from the auction is likely, not proven). From that date a mark on a stock listed with
no band counts only if that day's raw HIGH (upper) or raw LOW (lower) was at least 9.85% from the row's own PREV_CLOSE. An unknown band status,
a missing price or a PREV_CLOSE not above 0 keeps the mark; fixed-band stocks and earlier dates are untouched. The prices are the raw
(unadjusted) columns the Stage 4 file keeps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Collection, Sequence

import numpy as np
import pandas as pd
from loguru import logger
from tqdm import tqdm

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from data import incremental as inc
from config import ADJUSTED_PRICES_DIR, CIRCUIT_FEATURES_CHECKPOINT, CIRCUIT_FEATURES_DIR, PRICE_BAND_HITS_DIR, SEC_LIST_DIR
from data.trading_calendar import trading_sessions
from features.blocks.common import prune_orphaned_symbol_files, validated_sessions

CIRCUIT_SERIES = "EQ"                # Stage 4 (adjust_prices.py) keeps SERIES == "EQ" only
BAND_COLUMNS = ["price_band_pct", "is_no_band", "band_is_inferred"]
HIT_COLUMNS = ["hit_upper_circuit", "hit_lower_circuit"]
FEATURE_COLUMNS = ["date", *BAND_COLUMNS, "is_missing_circuit_band", *HIT_COLUMNS, "is_missing_circuit_hits"]
OUTPUT_COLUMNS = ["symbol", *FEATURE_COLUMNS]
PRICE_COLUMNS = ["HIGH", "LOW", "PREV_CLOSE"]             # raw, never the adjusted ones
# Fixed by forward amendment 6; deliberately not settings.
NO_BAND_RULE_FROM = pd.Timestamp("2026-08-03")
NO_BAND_MIN_MOVE = 0.0985
_MOVE_TOLERANCE = 1e-9                                    # a move of exactly 9.85% must not fall short by a rounding error


def compute_circuit_features(dates: Sequence, bands: pd.DataFrame, hits: pd.DataFrame, hit_file_dates: Collection,
                             sessions: Sequence[date], inferred: pd.DataFrame | None = None, *,
                             prices: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    Parameters
    ----------
    dates          : the symbol's ascending row dates (its Stage 4 date spine).
    bands          : this symbol's EQ rows of the sec_list files: {DATE (the FILE's date), BAND_PCT, IS_NO_BAND}, one row per file date.
    hits           : this symbol's EQ rows of the bh files: {DATE, HIT in {'H', 'L'}}.
    hit_file_dates : every date a bh list was published (including days on which nobody hit a band).
    sessions       : ascending trading-session dates (the global calendar): 'previous session' means the previous one of these.
    inferred       : optional {DATE (a ROW date), BAND_PCT} from a measured inference method, used only where no exact band exists.
    prices         : this symbol's {DATE (a ROW date), HIGH, LOW, PREV_CLOSE}, raw. Required as soon as a row holds a no-band mark from
                     NO_BAND_RULE_FROM (refused otherwise, so that no caller can skip the rule by leaving it out).

    Causal: a row depends only on the previous session's band file, that session's own hit list and that session's own prices.
    """
    sess = validated_sessions(sessions)
    rows = pd.DatetimeIndex(pd.to_datetime(list(dates))).normalize()
    if bands["DATE"].duplicated().any():
        raise ValueError("more than one band row for the same file date")
    published = rows.isin(pd.DatetimeIndex(pd.to_datetime(list(hit_file_dates))).normalize())

    # BAND: the file dated the previous SESSION.
    position = sess.get_indexer(rows)
    previous = pd.DatetimeIndex([sess[p - 1] if p >= 1 else pd.NaT for p in position])
    by_file = bands.assign(DATE=pd.to_datetime(bands["DATE"]).dt.normalize()).set_index("DATE")
    listed = previous.isin(by_file.index)
    exact_pct = by_file["BAND_PCT"].reindex(previous).to_numpy(float)
    exact_nb = by_file["IS_NO_BAND"].reindex(previous).astype("float64").to_numpy()
    pct = np.where(listed, exact_pct, np.nan)
    no_band = np.where(listed, exact_nb, np.nan)
    inferred_flag = np.where(listed, 0.0, np.nan)
    if inferred is not None and len(inferred):
        guess = inferred.assign(DATE=pd.to_datetime(inferred["DATE"]).dt.normalize()).set_index("DATE")["BAND_PCT"].reindex(rows).to_numpy(float)
        fill = ~listed & ~np.isnan(guess)
        pct, no_band, inferred_flag = np.where(fill, guess, pct), np.where(fill, 0.0, no_band), np.where(fill, 1.0, inferred_flag)
    known_band = ~np.isnan(no_band)

    # HITS: the bh file dated t. A hit on a date with no published list is not trusted.
    hit_days = hits.assign(DATE=pd.to_datetime(hits["DATE"]).dt.normalize())
    upper = rows.isin(pd.DatetimeIndex(hit_days.loc[hit_days["HIT"] == "H", "DATE"]))
    lower = rows.isin(pd.DatetimeIndex(hit_days.loc[hit_days["HIT"] == "L", "DATE"]))

    judged = np.asarray(rows >= NO_BAND_RULE_FROM) & (no_band == 1.0)
    if (judged & (upper | lower) & published).any():
        if prices is None:
            raise ValueError("a no-band mark from 3 August 2026 cannot be judged without the raw prices")
        day_prices = prices.assign(DATE=pd.to_datetime(prices["DATE"]).dt.normalize())
        if day_prices["DATE"].duplicated().any():
            raise ValueError("more than one price row for the same date")
        day_prices = day_prices.set_index("DATE")[PRICE_COLUMNS].reindex(rows).to_numpy(float)
        high, low, prev = day_prices[:, 0], day_prices[:, 1], day_prices[:, 2]
        prev = np.where(prev > 0, prev, np.nan)
        # a comparison with NaN is False, so a missing price keeps the mark
        upper = upper & ~(judged & (high / prev - 1.0 < NO_BAND_MIN_MOVE - _MOVE_TOLERANCE))
        lower = lower & ~(judged & (1.0 - low / prev < NO_BAND_MIN_MOVE - _MOVE_TOLERANCE))

    out = pd.DataFrame({
        "date": rows, "price_band_pct": pct, "is_no_band": no_band, "band_is_inferred": inferred_flag,
        "is_missing_circuit_band": ~known_band,
        "hit_upper_circuit": np.where(published, upper.astype(float), np.nan),
        "hit_lower_circuit": np.where(published, lower.astype(float), np.nan),
        "is_missing_circuit_hits": ~published,
    })
    return out[FEATURE_COLUMNS]


# ─── loaders and driver ──────────────────────────────────────────────────────────────────────────────────────────

def load_band_files(directory: Path = SEC_LIST_DIR, files: Sequence[Path] | None = None) -> pd.DataFrame:
    """Every EQ row of every sec_list file (or of `files`): {SYMBOL, DATE (file date), BAND_PCT, IS_NO_BAND}."""
    files = sorted(Path(directory).glob("*.parquet")) if files is None else files
    frames = [pd.read_parquet(p, columns=["DATE", "SYMBOL", "SERIES", "BAND_PCT", "IS_NO_BAND"]) for p in files]
    if not frames:
        return pd.DataFrame(columns=["SYMBOL", "DATE", "BAND_PCT", "IS_NO_BAND"])
    both = pd.concat(frames, ignore_index=True)
    return both[both["SERIES"] == CIRCUIT_SERIES].drop(columns="SERIES")


def load_hit_files(directory: Path = PRICE_BAND_HITS_DIR, files: Sequence[Path] | None = None) -> tuple[pd.DataFrame, set[pd.Timestamp]]:
    """(EQ hit rows {SYMBOL, DATE, HIT}, the set of every date a bh list was published, NIL days included)."""
    files = sorted(Path(directory).glob("*.parquet")) if files is None else files
    frames = [pd.read_parquet(p, columns=["DATE", "SYMBOL", "SERIES", "HIT"]) for p in files]
    if not frames:
        return pd.DataFrame(columns=["SYMBOL", "DATE", "HIT"]), set()
    both = pd.concat(frames, ignore_index=True)
    published = set(pd.to_datetime(both["DATE"]).dt.normalize().unique())
    named = both[(both["SERIES"] == CIRCUIT_SERIES) & both["SYMBOL"].notna()].drop(columns="SERIES")
    return named, published


def load_price_spine(symbol: str) -> pd.DataFrame:
    """The symbol's Stage 4 rows by date: DATE (its date spine) and the raw HIGH, LOW, PREV_CLOSE of each."""
    raw = pd.read_parquet(ADJUSTED_PRICES_DIR / f"{symbol}.parquet", columns=["DATE", *PRICE_COLUMNS])
    return raw.sort_values("DATE").reset_index(drop=True)


def _price_digest(prices: pd.DataFrame) -> str:
    """Hash of the raw prices the no-band rule can read: the rows from NO_BAND_RULE_FROM."""
    part = prices[pd.to_datetime(prices["DATE"]) >= NO_BAND_RULE_FROM]
    days = pd.to_datetime(part["DATE"]).to_numpy("datetime64[D]").astype("int64")
    return hashlib.sha256(days.tobytes() + part[PRICE_COLUMNS].to_numpy(float).tobytes()).hexdigest()


def removed_marks(windows: dict[str, list]) -> dict[str, dict[str, int]]:
    """For each named window (its sessions): {"upper": n, "lower": n} marks of the raw hit lists that the built files do not carry on rows of
    no-band stocks from 3 August 2026, and "no_list": the window's sessions without a published hit list (never read as "0 removed").
    A count only, for the verdict report: it reads and changes nothing else."""
    days = {name: {pd.Timestamp(d).normalize() for d in w if pd.Timestamp(d) >= NO_BAND_RULE_FROM} for name, w in windows.items()}
    wanted = set().union(*days.values()) if days else set()
    paths = [p for p in sorted(Path(PRICE_BAND_HITS_DIR).glob("*.parquet")) if p.stem in {f"{d.date()}" for d in wanted}]
    hits, published = load_hit_files(files=paths)
    listed = {(s, pd.Timestamp(d).normalize(), h) for s, d, h in zip(hits["SYMBOL"], hits["DATE"], hits["HIT"])}
    out = {name: {"upper": 0, "lower": 0, "no_list": len(w - published)} for name, w in days.items()}
    files = sorted(Path(CIRCUIT_FEATURES_DIR).glob("*.parquet"))
    if not files:
        raise ValueError("there is no built circuit file to count in")
    for path in files:
        f = pd.read_parquet(path, columns=["symbol", "date", "is_no_band", *HIT_COLUMNS])
        f = f[f["date"].isin(wanted) & (f["is_no_band"] == 1.0)]
        for symbol, day, up, lo in zip(f["symbol"], f["date"], f["hit_upper_circuit"], f["hit_lower_circuit"]):
            for name, w in days.items():
                if day in w:
                    out[name]["upper"] += int(up == 0.0 and (symbol, day, "H") in listed)
                    out[name]["lower"] += int(lo == 0.0 and (symbol, day, "L") in listed)
    return out


def verdict_mark_counts(sessions, first_week, last_due) -> dict[str, dict[str, int]]:
    """The two counts the verdict shows (owner and LEAD, 2026-12-23): the sessions from 3 August 2026 to the one before the first judged week
    (the rule shapes the calibration too), and from the first judged week to the session the last judged week is due."""
    sessions = pd.DatetimeIndex(sessions)
    first_week, last_due = pd.Timestamp(first_week), pd.Timestamp(last_due)
    return removed_marks({"before_first_judged_week": sessions[(sessions >= NO_BAND_RULE_FROM) & (sessions < first_week)],
                          "judged_weeks": sessions[(sessions >= first_week) & (sessions <= last_due)]})


def _load_checkpoint() -> set[str]:
    if CIRCUIT_FEATURES_CHECKPOINT.exists():
        return set(json.loads(CIRCUIT_FEATURES_CHECKPOINT.read_text())["completed_symbols"])
    return set()


def _save_checkpoint(completed: set[str]) -> None:
    CIRCUIT_FEATURES_CHECKPOINT.parent.mkdir(parents=True, exist_ok=True)
    CIRCUIT_FEATURES_CHECKPOINT.write_text(json.dumps({"completed_symbols": sorted(completed),
                                                       "updated_at": datetime.now(timezone.utc).isoformat()}))


def _input_record(day) -> dict:
    return {"bands": inc.input_hashes(SEC_LIST_DIR, day), "hits": inc.input_hashes(PRICE_BAND_HITS_DIR, day)}


def _prices_changed(recorded: dict | None, symbol: str, prices: pd.DataFrame, day: pd.Timestamp) -> bool:
    """True unless the symbol's raw prices are those the output was built from: through the day before D, or through D on a rerun. A re-served
    bhavcopy does not mark a symbol as changed, so the block has to see it itself."""
    was = (recorded or {}).get("prices", {}).get(symbol)
    dates = pd.to_datetime(prices["DATE"])
    return was not in (_price_digest(prices[dates < day]), _price_digest(prices[dates <= day]))


def _past_inputs_changed(recorded: dict | None, now: dict, prev: str) -> str | None:
    """A row before D uses band files dated before `prev` (the session before D) and hit files dated up to `prev`."""
    if recorded is None:
        return "no record of the input files the output was built from"
    for kind, keep in (("bands", lambda s: s < prev), ("hits", lambda s: s <= prev)):
        old = {k: v for k, v in recorded.get(kind, {}).items() if keep(k)}
        new = {k: v for k, v in now[kind].items() if keep(k)}
        if old != new:
            dates = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
            return f"a {kind} input file for a past date was added, removed or changed ({dates[0]})"
    return None


def run_circuits_incremental(day, changed=frozenset(), list_orphans_only: bool = True) -> dict:
    """R26c daily path. D's row depends only on the previous session's band file and D's own hit list. FULL path (the unchanged computation) for: a changed
    symbol, a missing or inconsistent feature file, and EVERYTHING when the watermark is not the previous session, a past input file was added, removed or
    changed, or either of D's two files holds rows of another date."""
    from data.ingest_common import write_parquet_atomic
    from signals.indicators import list_universe_symbols

    day = pd.Timestamp(day).normalize()
    sessions = trading_sessions()
    symbols = list_universe_symbols()
    prune_orphaned_symbol_files(CIRCUIT_FEATURES_DIR, symbols, list_only=list_orphans_only)
    out = {"appended": 0, "full": 0, "untouched": 0, "reasons": {}}
    prices = {s: load_price_spine(s) for s in symbols}
    spines = {s: pd.DatetimeIndex(p["DATE"]) for s, p in prices.items()}
    earlier = sorted({d for sp in spines.values() for d in sp if d < day})
    prev = earlier[-1].date() if earlier else None
    ok, why = inc.check_watermark(CIRCUIT_FEATURES_DIR, day, prev)
    record = _input_record(day)
    record["prices"] = {s: _price_digest(p[pd.to_datetime(p["DATE"]) <= day]) for s, p in prices.items()}
    built_from = inc.read_inputs(CIRCUIT_FEATURES_DIR)

    position = validated_sessions(sessions).get_indexer(pd.DatetimeIndex([day]))[0]
    band_day = pd.Timestamp(sessions[position - 1]).date().isoformat() if position >= 1 else None
    if ok:
        changed_past = "no previous session" if band_day is None else _past_inputs_changed(built_from, record, band_day)
        ok, why = (True, "") if changed_past is None else (False, changed_past)

    empty_bands = pd.DataFrame(columns=["DATE", "BAND_PCT", "IS_NO_BAND"])
    empty_hits = pd.DataFrame(columns=["DATE", "HIT"])
    bands_by, hits_by, hit_days = {}, {}, set()
    if ok:
        band_path, hit_path = SEC_LIST_DIR / f"{band_day}.parquet", PRICE_BAND_HITS_DIR / f"{day.date().isoformat()}.parquet"
        bands = load_band_files(files=[band_path]) if band_path.exists() else empty_bands.assign(SYMBOL=[])
        hits, hit_days = load_hit_files(files=[hit_path]) if hit_path.exists() else (empty_hits.assign(SYMBOL=[]), set())
        wrong = [d for d in pd.to_datetime(bands["DATE"]).dt.strftime("%Y-%m-%d").unique() if d != band_day]
        wrong += [d.strftime("%Y-%m-%d") for d in pd.to_datetime(sorted(hit_days)) if d != day]
        if wrong:
            ok, why = False, f"a file for the day holds rows of another date ({sorted(wrong)[0]})"
        else:
            bands_by = {s: g for s, g in bands.groupby("SYMBOL", sort=False)}
            hits_by = {s: g for s, g in hits.groupby("SYMBOL", sort=False)}

    full_symbols = []
    for symbol in symbols:
        spine = spines[symbol]
        path = CIRCUIT_FEATURES_DIR / f"{symbol}.parquet"
        reason = None
        if not ok:
            reason = why
        elif symbol in changed:
            reason = "its corporate actions changed"
        elif not path.exists():
            reason = "no feature file yet"
        elif _prices_changed(built_from, symbol, prices[symbol], day):
            reason = "its raw prices from 3 August 2026 are not those the file was built from"
        else:
            existing = pd.read_parquet(path)
            have_d = bool(len(existing)) and existing["date"].iloc[-1] == day
            base = existing.iloc[:-1] if have_d else existing
            before = pd.DatetimeIndex(spine[spine < day])
            if list(existing.columns) != OUTPUT_COLUMNS:
                reason = "the feature file's columns differ"
            elif len(base) != len(before) or not (pd.DatetimeIndex(base["date"]) == before).all():
                reason = "the feature file's dates differ from the spine before D"
        if reason is not None:
            inc.log_fallback("circuits", symbol, reason)
            out["reasons"][symbol] = reason
            full_symbols.append(symbol)
            continue
        if not len(spine) or spine[-1] != day:
            out["untouched"] += 1                                     # no D row in the spine: a full rebuild has none either
            continue
        new = compute_circuit_features(spine[-1:], bands_by.get(symbol, empty_bands), hits_by.get(symbol, empty_hits), hit_days, sessions,
                                       prices=prices[symbol].iloc[-1:])
        new.insert(0, "symbol", symbol)
        joined = pd.concat([base, new[OUTPUT_COLUMNS]], ignore_index=True).astype(existing.dtypes.to_dict())
        write_parquet_atomic(joined, path)
        out["appended"] += 1

    if full_symbols:
        all_bands = load_band_files(SEC_LIST_DIR)
        all_hits, all_hit_days = load_hit_files(PRICE_BAND_HITS_DIR)
        bands_by = {s: g for s, g in all_bands.groupby("SYMBOL", sort=False)}
        hits_by = {s: g for s, g in all_hits.groupby("SYMBOL", sort=False)}
        for symbol in full_symbols:
            features = compute_circuit_features(spines[symbol], bands_by.get(symbol, empty_bands), hits_by.get(symbol, empty_hits), all_hit_days, sessions,
                                                prices=prices[symbol])
            features.insert(0, "symbol", symbol)
            write_parquet_atomic(features[OUTPUT_COLUMNS], CIRCUIT_FEATURES_DIR / f"{symbol}.parquet")
            out["full"] += 1
    inc.write_inputs(CIRCUIT_FEATURES_DIR, record)
    inc.write_watermark(CIRCUIT_FEATURES_DIR, day)
    return out


def run_circuits_pipeline(resume: bool = True, inferred_by_symbol: dict[str, pd.DataFrame] | None = None,
                          list_orphans_only: bool = False) -> dict:
    """One Parquet per symbol, row-aligned to its Stage 4 rows, checkpointed after each symbol. Rerun with resume=False whenever the
    band or hit files change."""
    from data.ingest_common import write_parquet_atomic
    from signals.indicators import list_universe_symbols

    sessions = trading_sessions()
    symbols = list_universe_symbols()
    prune_orphaned_symbol_files(CIRCUIT_FEATURES_DIR, symbols, list_only=list_orphans_only)
    all_bands = load_band_files(SEC_LIST_DIR)
    all_hits, hit_days = load_hit_files(PRICE_BAND_HITS_DIR)
    bands_by, hits_by = ({s: g for s, g in all_bands.groupby("SYMBOL", sort=False)}, {s: g for s, g in all_hits.groupby("SYMBOL", sort=False)})
    empty_bands = pd.DataFrame(columns=["DATE", "BAND_PCT", "IS_NO_BAND"])
    empty_hits = pd.DataFrame(columns=["DATE", "HIT"])
    completed = _load_checkpoint() if resume else set()
    remaining = [s for s in symbols if s not in completed]
    logger.info(f"circuits pipeline: {len(symbols):,} symbols, {len(completed):,} done, {len(remaining):,} remaining; "
                f"{len(all_bands):,} band rows over {all_bands['DATE'].nunique():,} files, {len(all_hits):,} hit rows over {len(hit_days):,} lists")
    rows = with_band = with_hits = 0
    digests: dict[str, str] = {}
    market_last = None
    for symbol in tqdm(remaining, desc="circuit features"):
        prices = load_price_spine(symbol)
        features = compute_circuit_features(pd.DatetimeIndex(prices["DATE"]), bands_by.get(symbol, empty_bands), hits_by.get(symbol, empty_hits),
                                            hit_days, sessions, (inferred_by_symbol or {}).get(symbol), prices=prices)
        digests[symbol] = _price_digest(prices)
        features.insert(0, "symbol", symbol)
        write_parquet_atomic(features[OUTPUT_COLUMNS], CIRCUIT_FEATURES_DIR / f"{symbol}.parquet")
        if len(features):
            market_last = features["date"].max() if market_last is None else max(market_last, features["date"].max())
        rows += len(features)
        with_band += int((~features["is_missing_circuit_band"]).sum())
        with_hits += int((~features["is_missing_circuit_hits"]).sum())
        completed.add(symbol)
        _save_checkpoint(completed)
    # R26c: only a run that wrote every symbol proves which inputs the whole output was built from
    if market_last is not None and len(remaining) == len(symbols) and not inferred_by_symbol:
        inc.write_inputs(CIRCUIT_FEATURES_DIR, {**_input_record(market_last), "prices": digests})
        inc.write_watermark(CIRCUIT_FEATURES_DIR, market_last)
    summary = {"symbols_written": len(remaining), "rows": rows, "rows_with_band": with_band, "rows_with_hits": with_hits}
    logger.success(f"circuits pipeline complete: {summary}")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LYNX Stage 10 — circuits feature block")
    parser.add_argument("--no-resume", action="store_true", help="ignore checkpoint, recompute all")
    parser.add_argument("--list-orphans-only", action="store_true", help="orphans are listed, not deleted; normal processing continues")
    parser.add_argument("--incremental", action="store_true", help="R26c daily path: append --day; full path for --changed-file symbols and any failed precondition")
    parser.add_argument("--day")
    parser.add_argument("--changed-file")
    args = parser.parse_args()
    if args.incremental:
        if not args.day or not args.changed_file:
            parser.error("--incremental needs --day and --changed-file")
        logger.info(f"circuits incremental {args.day}: " + str(run_circuits_incremental(args.day, inc.read_changed_file(Path(args.changed_file), args.day))))
        raise SystemExit(0)
    run_circuits_pipeline(resume=not args.no_resume, list_orphans_only=args.list_orphans_only)
