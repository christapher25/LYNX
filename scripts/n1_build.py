"""R27-N1 end to end: discover -> fetch -> parse -> ISIN -> changes table; today's seven lists -> base by reverse reconstruction -> versioned tables + report.

DEV probes use a SHORT range and --out-dir in a scratch folder. The full 2015+ crawl is a run_job job started by LEAD (--allow-long).
Nothing is repaired: unparsed documents, unresolved symbols and conflicting undos are listed in build_report.json and the exit code is 1.

    python scripts/n1_build.py --from 2020-03-01 --to 2020-03-31 --out-dir <scratch> [--as-of 2015-01-01] [--allow-long]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd                                          # noqa: E402

import config                                                # noqa: E402
from constituents import build, discover, fetch, isin, parse, supersede  # noqa: E402
from constituents.schema import CHANGE_COLUMNS, INDEX_COUNTS, NOTICE_COLUMNS  # noqa: E402

LIST_FILES = {"Nifty 50": "ind_nifty50list.csv", "Nifty Next 50": "ind_niftynext50list.csv", "Nifty 100": "ind_nifty100list.csv",
              "Nifty 200": "ind_nifty200list.csv", "Nifty 500": "ind_nifty500list.csv", "Nifty Midcap 150": "ind_niftymidcap150list.csv",
              "Nifty Smallcap 250": "ind_niftysmallcap250list.csv"}
LIST_BASE = "https://nsearchives.nseindia.com/content/indices/"
IST = timezone(timedelta(hours=5, minutes=30))
CHUNK_DAYS = 90
PAUSE_S = 3


class Deps:
    """The outside world, replaceable in tests."""
    def session(self):
        return fetch.make_session()

    def get(self, session, url):
        return fetch.get(session, url)

    def pdf_text(self, raw):
        return parse.pdf_text(raw)

    def spans(self, start, end):
        return isin.isin_spans(config.BHAVCOPY_DIR, start, end)

    def sleep(self, s):
        time.sleep(s)

    def now(self):
        return datetime.now(timezone.utc).isoformat()


def run(start: date, end: date, out_dir: Path, as_of: date, allow_long: bool, deps: Deps | None = None) -> int:
    deps = deps or Deps()
    if (end - start).days > discover.MAX_DAYS_SHORT and not allow_long:
        print(f"range longer than {discover.MAX_DAYS_SHORT} days needs --allow-long (a run_job job started by LEAD)", file=sys.stderr)
        return 2
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"{out_dir} is not empty: a rebuild uses a new folder")
    session = deps.session()
    report = {"built_at": deps.now(), "range": [start.isoformat(), end.isoformat()], "as_of": as_of.isoformat(), "documents": [], "unparsed": [],
              "unresolved": [], "notice_conflicts": [], "references_without_rows": [], "superseded": [], "out_of_scope": {}, "lists": {}}
    cands, cur = [], start
    while cur <= end:
        stop = min(end, cur + timedelta(days=CHUNK_DAYS - 1))
        cands += discover.in_range(discover.parse_feed(deps.get(session, discover.feed_url(cur, stop))), cur, stop)
        cur = stop + timedelta(days=1)
        deps.sleep(PAUSE_S)
    seen, rows = set(), []
    for c in cands:
        if c["url"] in seen:
            continue
        seen.add(c["url"])
        raw = deps.get(session, c["url"])
        doc = {"url": c["url"], "date": c["date"].isoformat(), "sha256": build.sha256(raw), "bytes": len(raw)}
        try:
            r = parse.parse_circular(deps.pdf_text(raw), c["url"])
        except parse.ParseError as e:
            report["unparsed"].append({**doc, "why": str(e)})
            deps.sleep(PAUSE_S)
            continue
        doc.update(ref=r["ref"], rows=len(r["rows"]), modifies=r["modifies"])
        report["documents"].append(doc)
        for k, n in r["out_of_scope"].items():
            report["out_of_scope"][k] = report["out_of_scope"].get(k, 0) + n
        rows += r["rows"]
        deps.sleep(PAUSE_S)
    if rows:
        try:
            rows = isin.attach_isin(rows, deps.spans(min(r["effective_date"] for r in rows) - timedelta(days=7), max(r["effective_date"] for r in rows) + timedelta(days=7)))
        except isin.IsinError as e:
            report["unresolved"].append(str(e))
            rows = []
    changes = pd.DataFrame([{**{k: r[k] for k in CHANGE_COLUMNS + ["notice_id", "supersedes"] if k != "announced_at"},
                             "announced_at": pd.Timestamp(r["announced_at"], tz=IST).replace(hour=18)} for r in rows], columns=CHANGE_COLUMNS + ["notice_id", "supersedes"])
    changes, conflicts, unknown = supersede.resolve(changes)
    report["notice_conflicts"], report["references_without_rows"] = conflicts, unknown
    report["superseded"] = [{"notice_id": r.notice_id, "superseded_by": r.superseded_by, "index": r.index, "isin": r.isin, "action": r.action,
                             "effective_date": str(pd.Timestamp(r.effective_date).date())} for r in changes.itertuples() if r.superseded_by]
    today = {}
    for index, name in LIST_FILES.items():
        raw = deps.get(session, LIST_BASE + name)
        today[index] = {"rows": build.read_official_list(raw), "url": LIST_BASE + name, "fetched_at": deps.now(), "sha256": build.sha256(raw)}
        report["lists"][index] = {k: today[index][k] for k in ("url", "fetched_at", "sha256")} | {"members_today": len(today[index]["rows"])}
        deps.sleep(PAUSE_S)
    base, undo = build.build_base(today, changes, as_of)
    report.update(undone=undo["undone"], conflicts=undo["conflicts"], base_counts=undo["counts"],
                  base_count_mismatch={i: [n, INDEX_COUNTS[i]] for i, n in undo["counts"].items() if n != INDEX_COUNTS[i]})
    out_dir.mkdir(parents=True, exist_ok=True)
    base.to_parquet(out_dir / "base.parquet", index=False)
    changes.to_parquet(out_dir / "changes.parquet", index=False)
    (out_dir / "build_report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    bad = report["unparsed"] or report["unresolved"] or report["conflicts"] or report["notice_conflicts"]
    print(f"{len(cands)} candidate documents, {len(report['documents'])} parsed, {len(changes)} in-scope changes, {len(report['undone'])} undone, "
          f"{len(report['conflicts'])} undo conflicts, {len(report['notice_conflicts'])} notice conflicts, {len(report['unparsed'])} unparsed -> {out_dir}")
    return 1 if bad else 0


def main(argv=None, deps: Deps | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    ap.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--as-of", type=date.fromisoformat, default=date(2015, 1, 1))
    ap.add_argument("--allow-long", action="store_true")
    a = ap.parse_args(argv)
    return run(a.start, a.end, a.out_dir, a.as_of, a.allow_long, deps)


if __name__ == "__main__":
    raise SystemExit(main())
