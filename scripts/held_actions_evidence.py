"""HELD-ACTIONS: evidence list for the held corporate actions and the ISIN changes with an unexplained adjusted jump.

READ-ONLY on data/ and logs/. Nothing is applied and no correction file is made: the owner approves or refuses line by line afterwards.
A ratio is never taken from the price move: without a stated one the verdict is NO EVIDENCE.

    python scripts/held_actions_evidence.py --held <row21 proposed_changes.json> --out-dir <folder outside data/>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd                                        # noqa: E402
import pyarrow.parquet as pq                               # noqa: E402

import config                                              # noqa: E402
from kg.entities import is_ordinary, windows_of            # noqa: E402

TOLERANCE = 0.005
# LEAD round 2: fixed before any fit was computed
FIT_LOW, FIT_HIGH, MAX_GAP = 0.80, 1.25, 10
JUMP_HIGH, JUMP_LOW = 1.5, 0.67
RATIO_ACTIONS = {"split", "bonus", "consolidation"}
SERIES = ["EQ", "BE", "BZ", "SM", "ST"]          # the share's own series, in order of preference
_FV = r"(?:face\s+value\s+(?:of\s+)?)?(?:rs|re|inr)\.?\s*(\d+(?:\.\d+)?)\s*(?:/-)?"
_CHANGE = re.compile(rf"\bfrom\s+{_FV}(?:\s*(?:each|per\s+(?:equity\s+)?share))?\s+(?:in)?to\s+{_FV}(?:\s*(?:each|per\s+(?:equity\s+)?share))?", re.I)
# corporate-action feed subjects also write a split without "from": "Fv Split Rs.10/- To Rs.2/-"
_FEED_CHANGE = re.compile(r"(?:split|sub-?\s?division|consolidation)\D{0,40}?(?:rs|re)\.?\s*(\d+(?:\.\d+)?)\D{0,30}?\bto\b\s*(?:rs|re)\.?\s*(\d+(?:\.\d+)?)", re.I)
_SHARES = re.compile(r"split|sub-?\s?division|consolidat", re.I)


def face_value_factor(text: str) -> float | None:
    """Price factor for earlier dates (new face value / old) from a STATED split or consolidation; None when not stated or stated twice differently."""
    if not isinstance(text, str) or not _SHARES.search(text):
        return None
    found = {float(b) / float(a) for a, b in _CHANGE.findall(text) if float(a) > 0 and float(b) > 0 and float(a) != float(b)}
    return found.pop() if len(found) == 1 else None


def equity_bars(raw: pd.DataFrame) -> pd.DataFrame:
    """One raw bar per session of the share, whatever equity series it traded in (EQ first when two)."""
    bars = raw[raw["SERIES"].isin(SERIES)]
    order = bars["SERIES"].map(SERIES.index)
    return bars.assign(_o=order).sort_values(["DATE", "_o"], kind="stable").drop_duplicates("DATE").drop(columns="_o").reset_index(drop=True)


def price_evidence(bars: pd.DataFrame, adjusted: pd.DataFrame, day) -> dict:
    """NSE's figures from the raw bars (any equity series): the last close before `day` and PREV_CLOSE on the first session on or after it.
    adj_ratio is what the ADJUSTED file shows: its own (EQ only) rows either side of `day`, however far apart they are."""
    t = pd.Timestamp(day)
    p = bars.sort_values("DATE", kind="stable")
    before, after = p[p["DATE"] < t], p[p["DATE"] >= t]
    out = {"resume_date": None, "last_date": None, "last_close": None, "prev_close": None, "implied_factor": None, "adj_ratio": None, "move": None,
           "isin_changed": "not known"}
    if len(after):
        out["resume_date"] = str(after["DATE"].iloc[0].date())
    if not len(before) or not len(after):
        return out
    last, first = before.iloc[-1], after.iloc[0]
    out["last_date"] = str(last["DATE"].date())
    out["last_close"], out["prev_close"] = float(last["CLOSE"]), float(first["PREV_CLOSE"])
    if out["last_close"] > 0 and first.get("OPEN", 0) > 0:
        out["move"] = float(first["OPEN"]) / out["last_close"]
    if isinstance(last.get("ISIN"), str) and isinstance(first.get("ISIN"), str):
        out["isin_changed"] = "yes" if last["ISIN"] != first["ISIN"] else "no"
    if out["last_close"] > 0 and out["prev_close"] > 0:
        out["implied_factor"] = out["prev_close"] / out["last_close"]
    a = adjusted.sort_values("DATE", kind="stable")
    a0, a1 = a[a["DATE"] < t], a[a["DATE"] >= t]
    if len(a0) and len(a1) and a0["ADJ_CLOSE"].iloc[-1] > 0:
        out["adj_ratio"] = float(a1["ADJ_CLOSE"].iloc[0] / a0["ADJ_CLOSE"].iloc[-1])
    return out


def verdict(stated: float | None, implied: float | None, move: float | None, gap: int | None) -> str:
    """LEAD's rule. An unchanged PREV_CLOSE says nothing; a restated one decides. Otherwise the price may only support or oppose a STATED factor."""
    if stated is None or implied is None:
        return "NO EVIDENCE"
    if abs(implied - 1) > TOLERANCE:
        return "CONFIRMED BY NSE" if abs(implied / stated - 1) <= TOLERANCE else "CONTRADICTED"
    if move is None or gap is None or gap > MAX_GAP or FIT_LOW <= stated <= FIT_HIGH:      # such a factor cannot be told from an ordinary day
        return "NO EVIDENCE"
    return "SUPPORTED" if FIT_LOW - 1e-9 <= move / stated <= FIT_HIGH + 1e-9 else "CONTRADICTED"      # the limits are inclusive


def gap_sessions(sessions: list, last_date, first_date) -> int:
    """Market sessions from the last trade to the first day back (the next session is 1)."""
    return sum(pd.Timestamp(last_date) < s <= pd.Timestamp(first_date) for s in sessions)


def adjusted_ratio(adjusted: pd.DataFrame, start, end) -> float | None:
    """What the adjusted file shows between the last row before `start` and the first from `end`. It is EQ only, so the two rows can be far apart
    and hold OTHER actions: a cross-check, never the applied factor."""
    a = adjusted[(adjusted["CLOSE"] > 0) & (adjusted["ADJ_CLOSE"] > 0)].sort_values("DATE", kind="stable")
    before, after = a[a["DATE"] < pd.Timestamp(start)], a[a["DATE"] >= pd.Timestamp(end)]
    if not len(before) or not len(after):
        return None
    return float((before["ADJ_CLOSE"].iloc[-1] / before["CLOSE"].iloc[-1]) / (after["ADJ_CLOSE"].iloc[0] / after["CLOSE"].iloc[0]))


def recorded_factor(actions: pd.DataFrame, day) -> float:
    """The factor our data applies for ex date `day`: the product of the non-missing factors of that date's records (1 = nothing)."""
    ex = pd.to_datetime(actions["ex_date"])
    return float(actions.loc[ex == pd.Timestamp(day), "adjustment_factor"].dropna().astype(float).prod())


def cross_check(adjusted: pd.DataFrame, actions: pd.DataFrame, start, end, day, applied: float) -> str:
    """'' if the adjusted file agrees with the records of `day`; else name the other factors between its two rows."""
    seen = adjusted_ratio(adjusted, start, end)
    if abs(seen / applied - 1) <= TOLERANCE:
        return ""
    a = adjusted[(adjusted["CLOSE"] > 0) & (adjusted["ADJ_CLOSE"] > 0)]
    first, last = a.loc[a["DATE"] < pd.Timestamp(start), "DATE"].max(), a.loc[a["DATE"] >= pd.Timestamp(end), "DATE"].min()
    ex = pd.to_datetime(actions["ex_date"])
    other = actions[(ex > first) & (ex <= last) & (ex != pd.Timestamp(day)) & actions["adjustment_factor"].notna()]
    named = "; ".join(f"{r.raw_subject} ({pd.Timestamp(r.ex_date).date()}, factor {float(r.adjustment_factor):.4g})" for r in other.itertuples())
    return (f"adjusted file shows {seen:.4g} between {first.date()} and {last.date()}, records of this ex date {applied:.4g}: "
            f"{named or 'no other action record explains it'}")


def feed_factor(actions: list) -> float | None:
    """The factor of the (raw_subject, face_value) actions of ONE ex date. A bonus and a split in one line are both counted; the same factor of the
    same kind listed twice is one event."""
    from data.corporate_action_parser import adjustment_factor, parse_subject
    found = set()
    for subject, face in actions:
        parsed = parse_subject(subject, face)
        kind, factor = parsed.action_type.value, adjustment_factor(parsed)
        bonus, change = re.search(r"bonus\D{0,10}?(\d+)\s*:\s*(\d+)", subject, re.I), face_value_factor(subject)
        short = _FEED_CHANGE.search(subject)
        if change is None and short and float(short[1]) > 0 and float(short[1]) != float(short[2]):
            change = float(short[2]) / float(short[1])
        if change is not None:
            found.add(("split", round(change, 6)))
        # a bonus of preference shares or debentures does not change the equity share count
        if re.search(r"bonus\W+(?:\S+\W+){0,4}?(?:ncrps|preference|debentures?|ncds?)\b", subject, re.I):
            bonus, kind = None, "other"
        if bonus:
            found.add(("bonus", round(int(bonus[2]) / (int(bonus[1]) + int(bonus[2])), 6)))
        if factor and change is None and not bonus and kind in RATIO_ACTIONS:
            found.add((kind, round(float(factor), 6)))
    if not found:
        return None
    out = 1.0
    for _, f in sorted(found):
        out *= f
    return out


def is_jump(adj_ratio: float | None) -> bool:
    return adj_ratio is not None and (adj_ratio > JUMP_HIGH or adj_ratio < JUMP_LOW)


def isin_changes(windows: dict) -> list:
    """(symbol, old ISIN, new ISIN, first session of the new one) for consecutive ORDINARY-share ISINs of one symbol."""
    out = []
    for symbol in sorted(windows):
        spans = sorted((w for w in windows[symbol] if is_ordinary(w[0])), key=lambda w: str(w[1]))
        out += [(symbol, a[0], b[0], str(b[1])[:10]) for a, b in zip(spans, spans[1:]) if a[0] != b[0]]
    return out


def check_out_dir(out_dir: Path) -> Path:
    out_dir = Path(out_dir).resolve()
    banned = [(ROOT / "data").resolve(), (ROOT / "logs").resolve(), Path(config.RAW_DATA_DIR).parent.resolve(), Path(config.PROCESSED_DATA_DIR).resolve()]
    # in a worktree the folders inside data/ are junctions into the main checkout: ban what they resolve to, and that checkout's data/ and logs/
    for child in (ROOT / "data").glob("*"):
        real = child.resolve()
        banned.append(real)
        if real.parent.name == "data":
            banned += [real.parent, real.parent.parent / "logs"]
    for b in banned:
        if out_dir == b or b in out_dir.parents:
            raise ValueError(f"the output folder may not be under data/ or logs/: {out_dir}")
    return out_dir


def jump_cause(bars: pd.DataFrame, adjusted: pd.DataFrame, day, ex_date, applied: float) -> str:
    """Why a row whose factor is already right still jumps in the adjusted file: the file holds EQ rows only. Walk every session of the share
    between the two adjusted rows around `day`, with the applied factor taken out on the ex date."""
    a = adjusted.sort_values("DATE", kind="stable")
    before, after = a[a["DATE"] < pd.Timestamp(day)], a[a["DATE"] >= pd.Timestamp(day)]
    if not len(before) or not len(after):
        return "NOT EXPLAINED: no adjusted rows on both sides"
    span = bars[(bars["DATE"] >= before["DATE"].iloc[-1]) & (bars["DATE"] <= after["DATE"].iloc[0])].sort_values("DATE", kind="stable")
    other = span[span["SERIES"] != "EQ"]
    steps = (span["CLOSE"] / span["CLOSE"].shift(1)).iloc[1:]
    dates = span["DATE"].iloc[1:]
    ex_rows = dates[dates >= pd.Timestamp(ex_date)].index
    if len(ex_rows) and span["DATE"].iloc[0] < pd.Timestamp(ex_date):
        steps.loc[ex_rows[0]] = steps.loc[ex_rows[0]] / applied
    big = steps[(steps > JUMP_HIGH) | (steps < JUMP_LOW)]
    if len(big):
        return f"NOT EXPLAINED: one session moves {big.iloc[0]:.3g}x on {span.loc[big.index[0], 'DATE'].date()}"
    if not len(other):
        return "NOT EXPLAINED: no trading in another series between the two adjusted rows"
    return f"{len(other)} session(s) traded in {'/'.join(sorted(set(other['SERIES'])))} that the adjusted EQ file skips; no single session jumps"


def _feed_ratio(actions: pd.DataFrame, day) -> tuple:
    """(factor, ex date, subjects, other subjects) from the corporate-actions feed, ex date from 200 days before `day` to 10 after."""
    ex = pd.to_datetime(actions["ex_date"])
    near = actions[(ex >= pd.Timestamp(day) - pd.Timedelta(days=200)) & (ex <= pd.Timestamp(day) + pd.Timedelta(days=10))]
    stated, others = {}, []
    for r in near.itertuples(index=False):
        if feed_factor([(r.raw_subject, r.face_value)]) is not None:
            stated.setdefault(str(pd.Timestamp(r.ex_date).date()), []).append((r.raw_subject, r.face_value))
        elif re.search(r"demerger|scheme|dividend|arrangement", r.raw_subject, re.I):
            others.append(f"{pd.Timestamp(r.ex_date).date()}: {r.raw_subject}")
    if not stated:
        return None, None, [], others
    ex_date = max(stated)
    return feed_factor(stated[ex_date]), ex_date, [s for s, _ in stated[ex_date]], others


def _announced_ratio(ann: pd.DataFrame, day) -> tuple:
    """(factor, quote, url) from announcements published from 200 days before `day` to 10 after; None when they disagree."""
    at = pd.to_datetime(ann["PUBLISHED_DATE"])
    near = ann[(at >= pd.Timestamp(day) - pd.Timedelta(days=200)) & (at <= pd.Timestamp(day) + pd.Timedelta(days=10))]
    found = [(face_value_factor(r.TEXT), r) for r in near.itertuples(index=False)]
    found = [(f, r) for f, r in found if f is not None]
    if not found or len({round(f, 6) for f, _ in found}) != 1:
        return None, None, None
    f, r = found[-1]
    return f, f"{str(r.PUBLISHED_DATE)[:10]} {r.CATEGORY}: {r.TEXT}", r.ATTACHMENT_URL


def build(held: list, windows: dict, bars_of, adjusted_of, actions_of, ann: pd.DataFrame, universe: dict, sessions: list) -> tuple[pd.DataFrame, dict]:
    changes = isin_changes(windows)
    jumps = [c for c in changes if is_jump(price_evidence(bars_of(c[0]), adjusted_of(c[0]), c[3])["adj_ratio"])] if changes else []
    cases, used = [], set()
    for h in held:
        day = h["ex_date"]
        match = next((c for c in jumps if c[0] == h["symbol"] and -10 <= (pd.Timestamp(c[3]) - pd.Timestamp(h["ex_date"])).days <= 200), None)
        if match:
            used.add(match)
        cases.append((h["symbol"], match[3] if match else day, h, match))
    cases += [(c[0], c[3], None, c) for c in jumps if c not in used]
    rows = []
    for symbol, day, h, change in cases:
        said = ann[ann["TICKER"] == symbol]
        factor, kind, source, ex_date, other = None, None, "", None, []
        feed_factor_, feed_ex, subjects, other = _feed_ratio(actions_of(symbol), day)
        if h is not None:
            factor, kind, ex_date = float(h.get("combined_factor") or h["new_factor"]), h["action_type"], h["ex_date"]
            source = f"held list (row21 proposed_changes.json) {symbol} {h['ex_date']}: \"{h['raw_subject']}\""
        elif feed_factor_ is not None:
            factor, kind, ex_date = feed_factor_, "split/bonus", feed_ex
            source = f"data/raw/corporate_actions/{symbol}.parquet {feed_ex}: " + "; ".join(f'"{s}"' for s in subjects)
        else:
            factor, quote, url = _announced_ratio(said, day)
            if factor is not None:
                kind, source = "consolidation" if factor > 1 else "split", f"announcements on disk, {url} \"{quote}\""
        if factor is None and other:
            kind, source = "demerger/dividend/scheme", " | ".join(other)
        # the price is measured on the EX date; only without one, on the resume or ISIN-change day
        bars, adjusted = bars_of(symbol), adjusted_of(symbol)
        measured = ex_date or day
        ev = price_evidence(bars, adjusted, measured)
        jump = price_evidence(bars, adjusted, day)["adj_ratio"]
        gap = None if ev["last_date"] is None or ev["resume_date"] is None else gap_sessions(sessions, ev["last_date"], ev["resume_date"])
        span = sorted(pd.Timestamp(d) for d in (day, measured))
        actions = actions_of(symbol)
        # the records of the ex date say what is applied; without adjusted rows that cannot be checked, so the row stays held
        applied = None if adjusted_ratio(adjusted, span[0], span[1]) is None else recorded_factor(actions, measured)
        differs = "" if applied is None else cross_check(adjusted, actions, span[0], span[1], measured, applied)
        remaining = None if factor is None or not applied else factor / applied
        result = "NOT A SPLIT" if kind == "demerger/dividend/scheme" else verdict(factor, ev["implied_factor"], ev["move"], gap)
        if result == "NOT A SPLIT":
            section, cause = "D", ""
        elif remaining is not None and abs(remaining - 1) <= TOLERANCE:
            section, cause = "B", jump_cause(bars, adjusted, day, measured, applied)
        elif remaining is not None and result in ("CONFIRMED BY NSE", "SUPPORTED"):
            section, cause = "A", ""
        else:
            section, cause = "C", "no stated ratio" if factor is None else "applied factor cannot be cross-checked (no adjusted rows)" if remaining is None else \
                f"{result.lower()}: fit {'n/a' if ev['move'] is None else format(ev['move'] / factor, '.3g')}, gap {gap} session(s)"
        cause = " | ".join(c for c in (cause, differs) if c)
        names = said["COMPANY_NAME"].dropna()
        years = sorted(y for y, syms in universe.items() if symbol in syms)
        rows.append({
            "symbol": symbol, "company": names.iloc[-1] if len(names) else "", "section": section, "type": kind or "unknown",
            "ex_date": ex_date or "", "measured_on": ev["resume_date"] or "", "stated_factor": factor, "applied_factor": applied,
            "remaining_factor": remaining if result != "NOT A SPLIT" else None, "verdict": result, "cause": cause,
            "proposed_factor": remaining if section == "A" else None,
            "last_close": ev["last_close"], "nse_prev_close": ev["prev_close"], "implied_factor": ev["implied_factor"], "move": ev["move"],
            "fit": None if factor is None or ev["move"] is None else ev["move"] / factor, "isin_changed": "yes" if change else ev["isin_changed"],
            "gap_sessions": gap, "adjusted_move": jump, "old_isin": change[1] if change else "", "new_isin": change[2] if change else "",
            "universe_years": " ".join(map(str, years)), "held_on_16_nov": h is not None, "source": source,
        })
    table = pd.DataFrame(rows)
    table = table.assign(_u=table["universe_years"] == "").sort_values(["_u", "symbol", "measured_on"], kind="stable").drop(columns="_u")
    jumped = {c[0] for c in jumps}
    counts = {"held": len(held), "ordinary_isin_changes": len(changes), "with_jump": len(jumps),
              "jump_symbols_in_universe": sum(any(s in v for v in universe.values()) for s in jumped), "rows": len(table)}
    return table.reset_index(drop=True), counts


def markdown(table: pd.DataFrame, counts: dict) -> str:
    def cell(v) -> str:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return ""
        return (f"{v:.4g}" if isinstance(v, float) else str(v)).replace("|", "/").replace("\n", " ")

    def block(title: str, part: pd.DataFrame) -> list:
        head = list(table.columns)
        return [f"\n## {title} ({len(part)})\n", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + \
               ["| " + " | ".join(cell(v) for v in r) + " |" for r in part.itertuples(index=False)]

    parts = {s: table[table["section"] == s] for s in "ABCD"}
    lines = ["# HELD-ACTIONS: evidence list. Nothing is applied; approve or refuse line by line.", "",
             f"Held on 16 November: {counts['held']}. Ordinary-share ISIN changes (same symbol): {counts['ordinary_isin_changes']}; with an adjusted move "
             f"above {JUMP_HIGH}x or below {JUMP_LOW}x: {counts['with_jump']} ({counts['jump_symbols_in_universe']} symbols in the universe). Rows: {counts['rows']}.",
             "Verdicts: " + ", ".join(f"{k} {v}" for k, v in table["verdict"].value_counts().items()) + ".",
             "", "- CONFIRMED BY NSE: NSE restated PREV_CLOSE and it matches the stated factor within 0.5%.",
             f"- SUPPORTED: not restated; open on the ex date / last close before it agrees with the stated factor (fit {FIT_LOW}-{FIT_HIGH}), at most {MAX_GAP} sessions.",
             f"- CONTRADICTED: restated to another ratio, or (at most {MAX_GAP} sessions) the fit is outside the band.",
             "- NO EVIDENCE: no stated factor, no price, a longer gap, or a factor too close to 1 to see. No ratio is ever taken from the price.",
             "- stated = the TOTAL the documents give; applied = what our data applies today; **remaining = stated / applied. Only the remaining factor is "
             "ever applied, never the stated total on top.**"]
    lines += [f"\n## A. The owner decides ({len(parts['A'])})", ""]
    for n, r in enumerate(parts["A"].itertuples(index=False), 1):
        where = f"in the universe ({r.universe_years})" if r.universe_years else "not in the universe"
        lines.append(f"{n}. {r.symbol}{f' ({r.company})' if r.company else ''}, {r.ex_date or r.measured_on}: applied today {r.applied_factor:.4g}, "
                     f"remains {r.remaining_factor:.4g} (stated {r.stated_factor:.4g}); {r.verdict}; {where}." + (f" NOTE: {r.cause}." if r.cause else ""))
    lines += ["", "Evidence for section A:"] + block("A", parts["A"])[1:]
    lines += block("B. Already right: nothing to do (the cause column says why the adjusted price still jumps)", parts["B"])
    lines += block("C. Stays held: no evidence or contradicted (reason in the cause column)", parts["C"])
    # contradicted only by NSE's restated close: the rule stands, the owner sees the numbers
    c = parts["C"]
    for r in c[(c["verdict"] == "CONTRADICTED") & c["fit"].between(FIT_LOW, FIT_HIGH)].itertuples(index=False):
        lines += ["", f"- {r.symbol} {r.ex_date or r.measured_on}: stated {r.stated_factor:.4g}, open/last close {r.move:.2f}, "
                      f"NSE PREV_CLOSE {r.nse_prev_close:.2f} against last close {r.last_close:.2f}. The owner decides it separately."]
    lines += block("Demergers, dividends and schemes (no factor)", parts["D"])
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--held", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    out = check_out_dir(args.out_dir)
    from data.entity_resolution import build_symbol_master
    held = [c for c in json.loads(args.held.read_text(encoding="utf-8"))["changes"] if c["check_combined"] != "consistent"]
    windows: dict = {}
    for isin, symbol, first, last in windows_of(build_symbol_master(Path(config.BHAVCOPY_DIR))):
        windows.setdefault(symbol, []).append((isin, first, last))
    wanted = sorted({c[0] for c in isin_changes(windows)} | {h["symbol"] for h in held})
    parts = [pq.read_table(f, columns=["SYMBOL", "SERIES", "OPEN", "CLOSE", "PREV_CLOSE", "ISIN"], filters=[("SYMBOL", "in", wanted), ("SERIES", "in", SERIES)])
             .to_pandas().assign(DATE=pd.Timestamp(f.stem)) for f in sorted(Path(config.BHAVCOPY_DIR).glob("*.parquet"))]
    raw = {s: equity_bars(g) for s, g in pd.concat(parts, ignore_index=True).groupby("SYMBOL")}
    empty = pd.DataFrame({"DATE": pd.to_datetime([]), "SERIES": [], "OPEN": [], "CLOSE": [], "PREV_CLOSE": [], "ISIN": []})
    cache: dict = {}

    def bars_of(symbol):
        return raw.get(symbol, empty)

    def adjusted_of(symbol):
        if symbol not in cache:
            f = Path(config.ADJUSTED_PRICES_DIR) / f"{symbol}.parquet"
            cache[symbol] = pq.read_table(f, columns=["DATE", "CLOSE", "ADJ_CLOSE"]).to_pandas().assign(DATE=lambda d: pd.to_datetime(d["DATE"])) \
                if f.exists() else pd.DataFrame({"DATE": pd.to_datetime([]), "CLOSE": [], "ADJ_CLOSE": []})
        return cache[symbol]

    def actions_of(symbol):
        f = Path(config.CORPORATE_ACTIONS_DIR) / f"{symbol}.parquet"
        cols = ["ex_date", "raw_subject", "face_value", "adjustment_factor"]
        return pd.read_parquet(f, columns=cols) if f.exists() else pd.DataFrame(columns=cols)

    ann = pd.concat([pq.read_table(f, columns=["PUBLISHED_DATE", "TICKER", "COMPANY_NAME", "CATEGORY", "TEXT", "ATTACHMENT_URL"],
                                   filters=[("TICKER", "in", wanted)]).to_pandas() for f in sorted(Path(config.ANNOUNCEMENTS_DIR).glob("*.parquet"))], ignore_index=True)
    universe = {int(f.stem): set(pq.read_table(f, columns=["SYMBOL"]).column(0).to_pylist()) for f in Path(config.UNIVERSE_DIR).glob("*.parquet")}
    sessions = [pd.Timestamp(f.stem) for f in sorted(Path(config.BHAVCOPY_DIR).glob("*.parquet"))]
    table, counts = build(held, windows, bars_of, adjusted_of, actions_of, ann, universe, sessions)
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "HELD-ACTIONS-evidence.csv", index=False)
    (out / "HELD-ACTIONS-evidence.md").write_text(markdown(table, counts), encoding="utf-8")
    print(counts)
    print(table["verdict"].value_counts().to_dict())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
