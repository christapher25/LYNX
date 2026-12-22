"""CA-COMBINED item 1: every split, bonus and consolidation record against what the adjusted prices apply. Evidence only.

READ-ONLY on data/ and logs/. Verdicts follow the rule declared for HELD-ACTIONS (scripts/held_actions_evidence.py), unchanged.

    python scripts/ca_combined_evidence.py --d3 <HELD-ACTIONS-evidence.csv> --out-dir <folder outside data/ and logs/>
"""
from __future__ import annotations

import argparse
import bisect
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from data import corporate_action_parser as P  # noqa: E402
from data.entity_resolution import build_symbol_master  # noqa: E402
from kg.entities import windows_of  # noqa: E402
from scripts import held_actions_evidence as H  # noqa: E402

BEFORE, AFTER = 40, 15                 # sessions of raw bars read either side of an ex date
NEAR, MOVE_LOW, MOVE_HIGH = 5, 0.6, 1.67

_NAMES_BONUS = re.compile(r"bonus|\bbon(?![a-z])", re.I)      # "Bon-1:1" is NSE's short form ("Bond" is not)
# a face-value change may be named by a word ("Fv Splt", "Spl-Rs10 To Rs2") or only by its "Rs a To Rs b"
_NAMES_CHANGE = re.compile(r"split|splt|sub-?\s*div|consolidat|face\s*value|\bfv\b|r[se]\.?\s*\d+(?:\.\d+)?\s*/?-?\s*(?:per\s*share\s*)?to\s*r[se]\.?\s*\d", re.I)
# short forms glue the words together: "Fv Spl-Rs10tors5", "Rs.5tore.1", "Rs10to 4"
_GLUED_TO = re.compile(r"(\d)\s*to\s*(?=r[se]|\.?\d)", re.I)
_PLAIN = re.compile(r"\br[se]\.?\s*(\d+(?:\.\d+)?)\s*/?-?\s*(?:per\s*share\s*)?\bto\b\s*(?:r[se]\.?)?\s*(\d*\.?\d+)", re.I)
_NO_RUPEE = re.compile(r"from\s+(\d+(?:\.\d+)?)\s*/-?\s*to\s+(?:face\s*value\s*)?(\d+(?:\.\d+)?)\s*/-", re.I)
_NOT_EQUITY = re.compile(r"\bbon(?:us)?(?![a-z])\W*(?:\S+\W+){0,4}?(?:ncrps|preference|pref\b|debentures?|deb\d*\b|ncds?\b|warrants?|bonds?\b)", re.I)
_BONUS = re.compile(r"\bbon(?:us)?(?![a-z])\D{0,40}?(\d+)\s*(?::|for|/)\s*(\d+)", re.I)


def _change_factor(subject: str) -> float | None:
    """New price / old price of the face-value change named in the subject; None when it cannot be read."""
    subject = _GLUED_TO.sub(r"\1 To ", subject)
    found = H.face_value_factor(subject)
    if found is not None:
        return found
    keyword = _NAMES_CHANGE.search(subject)
    for m in (H._FEED_CHANGE.search(subject), P._SPLIT_FROM_TO.search(subject), P._SPLIT_FACE_VALUE.search(subject, keyword.start() if keyword else 0),
              _NO_RUPEE.search(subject), _PLAIN.search(subject)):
        if m and float(m[1]) > 0 and float(m[2]) > 0 and float(m[1]) != float(m[2]):
            return float(m[2]) / float(m[1])
    return None


def stated_total(subjects: list) -> tuple[float | None, str]:
    """(factor, note) that the texts of ONE ex date give. Every half that is named must be readable, else there is no factor: never half of one.
    A bonus of preference shares, debentures and the like counts 1 (the equity share count does not change)."""
    found, notes = set(), []
    for subject in subjects:
        if re.search(r"capital\s*reduction", subject, re.I):
            return None, "capital reduction on the same date: the net factor is not in the text"
        bonus, change = bool(_NAMES_BONUS.search(subject)), bool(_NAMES_CHANGE.search(subject))
        if bonus and _NOT_EQUITY.search(subject):
            bonus = False
            found.add(("non-equity", 1.0))
            notes.append("not an equity bonus")
        elif bonus:
            m = _BONUS.search(subject)
            if not m or int(m[1]) + int(m[2]) == 0:
                return None, "bonus ratio unreadable"
            found.add(("bonus", round(int(m[2]) / (int(m[1]) + int(m[2])), 6)))
        # "Agm/Spl/Bon-1:1": a bare "Spl" beside a bonus may be a second half that states no ratio
        if not change and re.search(r"\bspl\b(?!\W*(?:int\W*)?div)", subject, re.I) and _NAMES_BONUS.search(subject):
            return None, "bare 'Spl' beside a bonus: possibly a split with no ratio"
        if change:
            factor = _change_factor(subject)
            if factor is None:
                return None, "face-value change unreadable"
            found.add(("change", round(factor, 6)))
        if (bonus or change) and re.search(r"rights", subject, re.I):
            notes.append("the same line also names rights: examine")
    if not found:
        return None, "no split, bonus or consolidation named"
    total = 1.0
    for _, factor in sorted(found):
        total *= factor
    return total, "; ".join(dict.fromkeys(notes))


def names_an_action(subject: str) -> bool:
    return bool(_NAMES_BONUS.search(subject) or _NAMES_CHANGE.search(subject))


def events_of(actions: pd.DataFrame) -> list:
    """(ex date, subjects naming a split/bonus/consolidation, applied factor, all subjects) for every ex date that has a factor or names one."""
    out = []
    ex = pd.to_datetime(actions["ex_date"], errors="coerce")
    for day, rows in actions.groupby(ex):
        named = [s for s in rows["raw_subject"] if names_an_action(s)]
        if named or rows["adjustment_factor"].notna().any():
            out.append((day, named, H.recorded_factor(rows, day), list(rows["raw_subject"])))
    return out


def group_of(stated, applied: float, verdict: str, price_on_applied: str) -> str:
    """A: missing or wrong factor, the documents and the price agree. R: a factor to remove (the text is not an equity action) that the price
    contradicts. C: differs but not settled. E: agrees with the text, yet the price contradicts it. OK: agrees."""
    if stated is None:
        return "C"
    if abs(stated / applied - 1) <= H.TOLERANCE:
        return "E" if abs(applied - 1) > H.TOLERANCE and price_on_applied == "CONTRADICTED" else "OK"
    if abs(stated - 1) <= H.TOLERANCE:
        return "R" if price_on_applied == "CONTRADICTED" else "C"
    return "A" if verdict in ("CONFIRMED BY NSE", "SUPPORTED") else "C"


def traded_as(symbol: str, isins: list, day, windows: list) -> str:
    """The symbol the company traded under around `day` (same ISIN issuer code): records are filed under today's symbol."""
    near = pd.Timedelta(days=20)
    issuers = {i[:7] for i in isins if isinstance(i, str) and i.startswith("INE")}
    names = {s for i, s, first, last in windows if i[:7] in issuers and pd.Timestamp(first) - near <= day <= pd.Timestamp(last) + near}
    return symbol if symbol in names or len(names) != 1 else names.pop()


def row_for(symbol: str, event: tuple, bars: pd.DataFrame, sessions: list) -> dict:
    day, named, applied, subjects = event
    stated, note = stated_total(named) if named else (None, "a factor is stored but no text names an action")
    empty = pd.DataFrame(columns=["DATE", "CLOSE", "ADJ_CLOSE"]).astype({"DATE": "datetime64[ns]"})
    ev = H.price_evidence(bars, empty, str(day.date()))
    gap = None if ev["last_date"] is None or ev["resume_date"] is None else H.gap_sessions(sessions, ev["last_date"], ev["resume_date"])
    verdict = H.verdict(stated, ev["implied_factor"], ev["move"], gap)
    on_applied = H.verdict(applied, ev["implied_factor"], ev["move"], gap)
    return {"symbol": symbol, "ex_date": str(day.date()), "stated_factor": stated, "applied_factor": applied,
            "remaining_factor": None if stated is None else stated / applied, "verdict": verdict, "price_on_applied": on_applied,
            "open_over_last_close": ev["move"], "nse_prev_over_last_close": ev["implied_factor"], "gap_sessions": gap,
            "group": group_of(stated, applied, verdict, on_applied), "note": note, "subjects": " | ".join(subjects)}


def big_moves(symbol: str, adjusted: pd.DataFrame, ex_dates: list, sessions: list) -> list:
    """One-session adjusted moves outside MOVE_LOW..MOVE_HIGH within NEAR sessions of any action record."""
    a = adjusted[adjusted["ADJ_CLOSE"] > 0].sort_values("DATE", kind="stable")
    index = [bisect.bisect_left(sessions, d) for d in a["DATE"]]
    near = [bisect.bisect_left(sessions, pd.Timestamp(d)) for d in ex_dates]
    values, out = a["ADJ_CLOSE"].to_numpy(), []
    for k in range(1, len(values)):
        move = values[k] / values[k - 1]
        if index[k] - index[k - 1] == 1 and (move < MOVE_LOW or move > MOVE_HIGH) and any(abs(index[k] - n) <= NEAR for n in near):
            out.append({"symbol": symbol, "date": str(a["DATE"].iloc[k].date()), "adjusted_move": float(move)})
    return out


def window(day, sessions: list) -> list:
    i = bisect.bisect_left(sessions, pd.Timestamp(day))
    return sessions[max(0, i - BEFORE): i + AFTER]


WHY_MISSED = """## Why the HELD-ACTIONS search did not list BAJFINANCE, TECHM, AVANTIFEED
It tested for a price jump only at the FIRST SESSION OF THE NEW ISIN. NSE changes the ISIN one or two sessions after the ex date (BAJFINANCE ex
2016-09-08, new ISIN 09-09; TECHM 2015-03-19 / 03-20; AVANTIFEED 2018-06-26 / 06-27; TITAN 2011-06-23 / 06-24), so the drop on the ex date was
outside the pair of rows it compared. Other gaps of the same search: an action with no ISIN change (a bonus) was never searched, and a jump smaller
than 1.5x / 0.67x was ignored.
Many subjects use short forms the parser does not read ("Fv Splt Frm Rs 10 To Re 1", "Fv Spl-Rs10tore1/Bon-1:1"): those store no factor or half. This list does not use ISIN changes: it starts from every action record."""


def markdown(table: pd.DataFrame, moves: pd.DataFrame, skipped_d3: int) -> str:
    def num(v):
        return "" if v is None or pd.isna(v) else f"{v:.4g}"

    titles = {"A": "A. Missing or wrong factor; documents and price agree", "R": "R. A factor to remove (not an equity action); the price contradicts it",
              "C": "C. Differs, not settled (reason shown)", "E": "E. Agrees with the text but the price contradicts it: examine"}
    lines = ["# CA-COMBINED item 1: evidence only. Nothing under data/ is changed.", "",
             f"Ex dates examined: {len(table) + skipped_d3} ({skipped_d3} already in D-3 and left out). "
             + ", ".join(f"{k} {int((table['group'] == k).sum())}" for k in ["A", "R", "C", "E", "OK"]) + ".",
             "stated = the total the texts of that ex date give; applied = the product of the stored factors; remaining = stated / applied (for a factor",
             "to remove, 1 / applied). verdict = the declared rule on the STATED factor (a factor within 0.80-1.25 cannot be told from an ordinary day);",
             "price = the same rule on the APPLIED factor. Lines of group OK are in the CSV only.", "", WHY_MISSED]
    number = 0
    for key, title in titles.items():
        part = table[table["group"] == key]
        for inside, where in ((True, "in the universe"), (False, "not in the universe")):
            rows = part[(part["universe_years"] != "") == inside]
            lines += ["", f"## {title}; {where} ({len(rows)})", "",
                      "| # | symbol | ex date | stated | applied | remaining | verdict | price | open/last | universe | note | text |", "|" + "---|" * 12]
            for r in rows.itertuples(index=False):
                number += 1
                lines.append(f"| {number} | {r.symbol} | {r.ex_date} | {num(r.stated_factor)} | {num(r.applied_factor)} | {num(r.remaining_factor)} | {r.verdict} | "
                             f"{r.price_on_applied} | {num(r.open_over_last_close)} | {r.universe_years} | {r.note} | {r.subjects.replace('|', '/')} |")
    lines += ["", f"## One-session adjusted moves outside {MOVE_LOW}-{MOVE_HIGH} within {NEAR} sessions of any action record ({len(moves)})", "",
              "| symbol | date | adjusted move | explained by |", "|---|---|---|---|"]
    lines += [f"| {r.symbol} | {r.date} | {r.adjusted_move:.3g} | {r.explained} |" for r in moves.itertuples(index=False)]
    return "\n".join(lines) + "\n"


def explain(moves: list, table: pd.DataFrame, d3: set, sessions: list) -> pd.DataFrame:
    for m in moves:
        at = bisect.bisect_left(sessions, pd.Timestamp(m["date"]))
        near = lambda day: abs(bisect.bisect_left(sessions, pd.Timestamp(day)) - at) <= NEAR
        listed = table[(table["symbol"] == m["symbol"]) & (table["group"] != "OK") & table["ex_date"].map(near).astype(bool)]
        if len(listed):
            m["explained"] = f"listed line {listed['ex_date'].iloc[0]} (group {listed['group'].iloc[0]})"
        elif any(s == m["symbol"] and near(d) for s, d in d3):
            m["explained"] = "a D-3 line"
        else:
            m["explained"] = "NOT EXPLAINED"
    return pd.DataFrame(moves, columns=["symbol", "date", "adjusted_move", "explained"])


def collect(skip: set = frozenset(), applied_only: bool = False) -> tuple:
    """(rows, ex dates by symbol, subjects by symbol, sessions, skipped) from the real files, READ-ONLY. `applied_only` keeps the ex dates with
    a stored factor other than 1."""
    sessions = [pd.Timestamp(f.stem) for f in sorted(Path(config.BHAVCOPY_DIR).glob("*.parquet"))]
    events, ex_dates, skipped, isins, said = {}, {}, 0, {}, {}
    for f in sorted(Path(config.CORPORATE_ACTIONS_DIR).glob("*.parquet")):
        actions = pd.read_parquet(f, columns=["ex_date", "raw_subject", "adjustment_factor", "isin"])
        isins[f.stem] = list(actions["isin"].dropna().unique())
        said[f.stem] = list(zip(pd.to_datetime(actions["ex_date"], errors="coerce"), actions["raw_subject"]))
        ex_dates[f.stem] = list(pd.to_datetime(actions["ex_date"], errors="coerce").dropna().unique())
        for event in events_of(actions):
            if applied_only and abs(event[2] - 1) <= H.TOLERANCE:
                continue
            if (f.stem, str(event[0].date())) in skip:
                skipped += 1
            else:
                events.setdefault(f.stem, []).append(event)
    windows = windows_of(build_symbol_master(Path(config.BHAVCOPY_DIR)))
    then = {(s, e[0]): traded_as(s, isins[s], e[0], windows) for s, found in events.items() for e in found}
    needed: dict = {}
    for (symbol, day), old in then.items():
        for s in window(day, sessions):
            needed.setdefault(s, set()).add(old)
    frames = []
    for s, symbols in sorted(needed.items()):
        t = pd.read_parquet(Path(config.BHAVCOPY_DIR) / f"{s.date()}.parquet", columns=["SYMBOL", "SERIES", "OPEN", "CLOSE", "PREV_CLOSE", "ISIN"],
                            filters=[("SYMBOL", "in", sorted(symbols)), ("SERIES", "in", H.SERIES)])
        frames.append(t.assign(DATE=s))
    raw = dict(tuple(pd.concat(frames, ignore_index=True).groupby("SYMBOL")))
    none = pd.DataFrame(columns=["DATE", "SERIES", "OPEN", "CLOSE", "PREV_CLOSE", "ISIN"]).astype({"DATE": "datetime64[ns]"})
    universe = {int(f.stem): set(pd.read_parquet(f, columns=["SYMBOL"])["SYMBOL"]) for f in Path(config.UNIVERSE_DIR).glob("*.parquet")}

    rows = []
    for symbol, found in events.items():
        years = " ".join(str(y) for y in sorted(universe) if symbol in universe[y])
        for event in found:
            days = window(event[0], sessions)
            old = then[(symbol, event[0])]
            bars = H.equity_bars(raw.get(old, none))
            part = bars[(bars["DATE"] >= days[0]) & (bars["DATE"] <= days[-1])] if days else bars.iloc[:0]
            row = row_for(symbol, event, part, sessions) | {"universe_years": years}
            if old != symbol:
                row["note"] = "; ".join(x for x in (row["note"], f"traded then as {old}") if x)
            rows.append(row)
    return rows, ex_dates, said, sessions, skipped


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--d3", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    args = ap.parse_args(argv)
    out = H.check_out_dir(args.out_dir)
    held = pd.read_csv(args.d3)
    held = held[(held["section"] == "A") | ((held["symbol"] == "VERTOZ") & (held["stated_factor"] == 10))]
    d3 = {(r.symbol, str(r.ex_date)) for r in held.itertuples()}

    rows, ex_dates, said, sessions, skipped = collect(d3)
    moves = []
    for symbol, days in ex_dates.items():
        f = Path(config.ADJUSTED_PRICES_DIR) / f"{symbol}.parquet"
        if f.exists() and days:
            moves += big_moves(symbol, pd.read_parquet(f, columns=["DATE", "ADJ_CLOSE"]), days, sessions)
    table = pd.DataFrame(rows).sort_values(["group", "symbol", "ex_date"]).reset_index(drop=True)
    moved = explain(moves, table, d3, sessions)
    for i, m in moved[moved["explained"] == "NOT EXPLAINED"].iterrows():
        at = bisect.bisect_left(sessions, pd.Timestamp(m["date"]))
        near = [f"{d.date()} {t}" for d, t in said[m["symbol"]] if pd.notna(d) and abs(bisect.bisect_left(sessions, d) - at) <= NEAR]
        moved.at[i, "explained"] = "NOT EXPLAINED; records near: " + " / ".join(near).replace("|", "/")
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "CA-COMBINED-evidence.csv", index=False)
    (out / "CA-COMBINED-evidence.md").write_text(markdown(table, moved, skipped), encoding="utf-8")
    print(table["group"].value_counts().to_dict(), "moves", len(moved), moved["explained"].str.startswith("NOT EXPLAINED").sum(), "d3 skipped", skipped)


if __name__ == "__main__":
    main()
