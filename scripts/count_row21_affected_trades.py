"""R21-5 part B: how many M1, M1b, M2 and M3 trades and candidate weeks touched a row-21 symbol-date. Read-only.

    python -m scripts.count_row21_affected_trades --approved PATH --out logs/row21/affected_trades.md

Inputs: the approved file written by `scripts.apply_corp_action_reparse build-approved` (its `approved` and `held` lists) and the saved
FLOOR-run logs of each milestone (data/processed/m1, m1b, m2, m3: log_h{H}_floor_*.parquet; one row per candidate per week, `published`
marks a published trade). Only entries dated on or before the history cutoff 2026-09-29 count (later rows were never in the runs' history).

Per milestone, horizon, arm, window (whole; judged = decision date on/after the cell's first judged week, from its meta file, else
vanta.m1.OOS_START for M1/M1b) and list (approved / held, never merged):
  published_total                       published trades in the cell
  published_in_symbol                   ... in a listed symbol
  published_before_ex_date              ... decided strictly before one of the symbol's listed ex-dates (its adjusted prices change)
  published_spanning_ex_date            ... whose holding window [entry date, exit date] contains a listed ex-date (the label saw the move)
  published_spanning_entry_on_ex_date   ... of which the entry date IS the ex-date (both legs post-action: the return is in fact unaffected)
  published_lookback_contains_ex_date   ... whose 252-session feature look-back (ending at the decision date) contains a listed ex-date
  candidate_rows_in_symbol, candidate_weeks_with_symbol
Holding window: M2/M3 logs record entry_date and label_end_date. M1/M1b logs do not: entry = first session after the decision date,
exit = the session h-1 after entry (the maximum window; their barrier labels may exit earlier, so the spanning count is an upper bound).

Outputs: --out (Markdown), <out stem>.counts.csv (the table), <out stem>.csv (one row per published trade whose holding window contains a
listed ex-date). Nothing else is written.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

HISTORY_CUTOFF = pd.Timestamp("2026-09-29")
LOOKBACK_SESSIONS = 252
MILESTONES = (("M1", "m1"), ("M1b", "m1b"), ("M2", "m2"), ("M3", "m3"))
_LOG_RE = re.compile(r"^log_h(?P<h>\d+)_floor_(?P<arm>.+)\.parquet$")
COUNT_COLUMNS = ["published_total", "published_in_symbol", "published_before_ex_date", "published_spanning_ex_date",
                 "published_spanning_entry_on_ex_date", "published_lookback_contains_ex_date", "candidate_rows_in_symbol",
                 "candidate_weeks_with_symbol"]


def load_lists(path: Path) -> dict[str, pd.DataFrame]:
    """{approved, held}: one row per (symbol, ex_date <= cutoff, factor)."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for name in ("approved", "held"):
        rows = []
        for e in doc.get(name, []):
            if not e.get("ex_date"):
                continue
            ex = pd.Timestamp(e["ex_date"])
            if ex > HISTORY_CUTOFF:
                continue
            factor = e["new"].get("adjustment_factor") if name == "approved" else e.get("new_factor")
            rows.append((e["symbol"], ex, factor))
        out[name] = pd.DataFrame(rows, columns=["symbol", "ex_date", "factor"])
    return out


def _windows(log: pd.DataFrame, h: int, sessions: pd.DatetimeIndex) -> pd.DataFrame:
    log = log.copy()
    log["decision_date"] = pd.to_datetime(log["decision_date"])
    pos = sessions.searchsorted(log["decision_date"].to_numpy(), side="right")
    if "entry_date" in log.columns and "label_end_date" in log.columns:
        log["entry_date"] = pd.to_datetime(log["entry_date"])
        log["exit_date"] = pd.to_datetime(log["label_end_date"])
        log["window_source"] = "recorded"
    else:
        def at(p):
            return pd.DatetimeIndex([sessions[i] if i < len(sessions) else pd.NaT for i in p])
        log["entry_date"] = at(pos)
        log["exit_date"] = at(pos + h - 1)
        log["window_source"] = "derived (max window)"
    dec_pos = sessions.searchsorted(log["decision_date"].to_numpy(), side="right") - 1          # last session <= decision date
    start = np.clip(dec_pos - (LOOKBACK_SESSIONS - 1), 0, len(sessions) - 1)
    log["lookback_start"] = pd.DatetimeIndex(sessions[start])
    return log


def _flags(log: pd.DataFrame, lst: pd.DataFrame) -> pd.DataFrame:
    """Per log row: in_symbol, before_ex, spanning (+ the spanning ex-date / factor), entry_on_ex, lookback."""
    out = pd.DataFrame(index=log.index)
    out["in_symbol"] = log["symbol"].isin(set(lst["symbol"]))
    for c in ("before_ex", "spanning", "entry_on_ex", "lookback"):
        out[c] = False
    out["ex_date"], out["factor"] = pd.NaT, np.nan
    sub = log[out["in_symbol"]]
    if sub.empty:
        return out
    m = sub[["symbol", "decision_date", "entry_date", "exit_date", "lookback_start"]].reset_index().merge(lst, on="symbol")
    m["before_ex"] = m["decision_date"] < m["ex_date"]
    m["spanning"] = (m["entry_date"] <= m["ex_date"]) & (m["ex_date"] <= m["exit_date"])
    m["entry_on_ex"] = m["spanning"] & (m["entry_date"] == m["ex_date"])
    m["lookback"] = (m["lookback_start"] <= m["ex_date"]) & (m["ex_date"] <= m["decision_date"])
    g = m.groupby("index")
    for c in ("before_ex", "spanning", "entry_on_ex", "lookback"):
        out.loc[g[c].any().index, c] = g[c].any()
    span = m[m["spanning"]].sort_values("ex_date").drop_duplicates("index")
    out.loc[span["index"], "ex_date"] = span["ex_date"].to_numpy()
    out.loc[span["index"], "factor"] = span["factor"].to_numpy()
    return out


def _counts(log: pd.DataFrame, f: pd.DataFrame) -> dict:
    pub = log["published"].astype(bool)
    return {"published_total": int(pub.sum()), "published_in_symbol": int((pub & f["in_symbol"]).sum()),
            "published_before_ex_date": int((pub & f["before_ex"]).sum()),
            "published_spanning_ex_date": int((pub & f["spanning"]).sum()),
            "published_spanning_entry_on_ex_date": int((pub & f["entry_on_ex"]).sum()),
            "published_lookback_contains_ex_date": int((pub & f["lookback"]).sum()),
            "candidate_rows_in_symbol": int(f["in_symbol"].sum()),
            "candidate_weeks_with_symbol": int(log.loc[f["in_symbol"], "decision_date"].nunique())}


def _first_judged(directory: Path, h: int, arm: str, default: pd.Timestamp) -> tuple[pd.Timestamp, str]:
    variant = arm.split("_")[0] if arm.split("_")[0] in ("atr", "hold") else None
    names = [f"meta_h{h}_floor_{variant}.json"] if variant else [f"meta_h{h}_floor.json"]
    for n in names:
        p = directory / n
        if p.exists():
            fj = json.loads(p.read_text(encoding="utf-8")).get("first_judged_week")
            if fj:
                return pd.Timestamp(fj), n
    return default, f"vanta.m1.OOS_START {default.date()} (no meta file)"


def count(processed: Path, lists: dict[str, pd.DataFrame], sessions: pd.DatetimeIndex, oos_start: pd.Timestamp):
    rows, trades, notes = [], [], []
    for label, sub in MILESTONES:
        directory = processed / sub
        logs = sorted(p for p in directory.glob("log_h*_floor_*.parquet") if _LOG_RE.match(p.name)) if directory.is_dir() else []
        if not logs:
            notes.append(f"{label}: no saved logs (no floor-run log_h*_floor_*.parquet under {directory})")
            continue
        for p in logs:
            mt = _LOG_RE.match(p.name)
            h, arm = int(mt["h"]), mt["arm"]
            log = _windows(pd.read_parquet(p), h, sessions)
            fj, fj_src = _first_judged(directory, h, arm, oos_start)
            notes.append(f"{label} h={h} {arm}: {len(log):,} rows, windows {log['window_source'].iloc[0] if len(log) else '-'}, "
                         f"judged from {fj.date()} ({fj_src})")
            for lname, lst in lists.items():
                f = _flags(log, lst)
                for window, mask in (("whole", pd.Series(True, index=log.index)), ("judged", log["decision_date"] >= fj)):
                    rows.append({"milestone": label, "horizon": h, "impact": "floor", "arm": arm, "window": window, "list": lname,
                                 **_counts(log[mask], f[mask])})
                hit = log[log["published"].astype(bool) & f["spanning"]]
                for i, r in hit.iterrows():
                    trades.append({"milestone": label, "arm": arm, "horizon": h, "symbol": r["symbol"],
                                   "decision_date": r["decision_date"].date().isoformat(), "entry_date": r["entry_date"].date().isoformat(),
                                   "exit_date": r["exit_date"].date().isoformat(), "ex_date": f.at[i, "ex_date"].date().isoformat(),
                                   "factor": f.at[i, "factor"], "y_net": r.get("y_net"), "list": lname,
                                   "window_source": r["window_source"]})
    return pd.DataFrame(rows), pd.DataFrame(trades), notes


def _markdown(table: pd.DataFrame, trades: pd.DataFrame, notes: list[str], lists: dict, approved_path: Path) -> str:
    L = ["# Row 21: M1-M3 trades touching an approved or held corporate-action correction (read-only count)", "",
         f"Approved file: {approved_path}. Entries dated <= {HISTORY_CUTOFF.date()}: approved {len(lists['approved'])} in "
         f"{lists['approved']['symbol'].nunique()} symbols; held (NOT applied, still uncorrected) {len(lists['held'])} in "
         f"{lists['held']['symbol'].nunique()} symbols. Floor run only. Counts never merge the two lists.", "",
         "Columns: published = published trades; in_symbol = in a listed symbol; before_ex = decided before a listed ex-date of that symbol "
         "(its adjusted prices change); spanning = holding window [entry, exit] contains a listed ex-date (the label saw the move); "
         "of which entry_on_ex = entry on the ex-date (unaffected in fact); lookback = the 252-session feature look-back contains a listed "
         "ex-date; cand rows / cand weeks = candidate rows in a listed symbol and decision dates with at least one.", "",
         "## Inputs", ""] + [f"- {n}" for n in notes] + ["", "## Counts", ""]
    if table.empty:
        L.append("(no saved logs found)")
    else:
        L += ["| milestone | h | arm | window | list | published | in_symbol | before_ex | spanning | entry_on_ex | lookback | cand rows | cand weeks |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for _, r in table.sort_values(["milestone", "horizon", "arm", "window", "list"]).iterrows():
            L.append(f"| {r.milestone} | {r.horizon} | {r.arm} | {r.window} | {r.list} | {r.published_total} | {r.published_in_symbol} | "
                     f"{r.published_before_ex_date} | {r.published_spanning_ex_date} | {r.published_spanning_entry_on_ex_date} | "
                     f"{r.published_lookback_contains_ex_date} | {r.candidate_rows_in_symbol} | {r.candidate_weeks_with_symbol} |")
    L += ["", f"Published trades whose holding window contains a listed ex-date: {len(trades)} rows in the trade CSV "
              f"(approved {int((trades['list'] == 'approved').sum()) if len(trades) else 0}, held "
              f"{int((trades['list'] == 'held').sum()) if len(trades) else 0})."]
    return "\n".join(L) + "\n"


def main(argv=None, *, processed_dir: Path | None = None, sessions: pd.DatetimeIndex | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read-only count of M1-M3 trades touching a row-21 symbol-date.")
    ap.add_argument("--approved", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    import config
    from vanta.m1 import OOS_START
    if sessions is None:
        from data.trading_calendar import trading_sessions
        sessions = pd.DatetimeIndex(pd.to_datetime(trading_sessions()))
    lists = load_lists(a.approved)
    table, trades, notes = count(processed_dir or config.PROCESSED_DATA_DIR, lists, pd.DatetimeIndex(sessions), OOS_START)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(_markdown(table, trades, notes, lists, a.approved), encoding="utf-8")
    table.to_csv(a.out.with_suffix(".counts.csv"), index=False)
    cols = ["milestone", "arm", "horizon", "symbol", "decision_date", "entry_date", "exit_date", "ex_date", "factor", "y_net", "list",
            "window_source"]
    (trades if len(trades) else pd.DataFrame(columns=cols)).to_csv(a.out.with_suffix(".csv"), index=False)
    logger.info("written {} (+ .counts.csv, .csv): {} count rows, {} spanning published trades", a.out, len(table), len(trades))
    return 0


if __name__ == "__main__":
    sys.exit(main())
