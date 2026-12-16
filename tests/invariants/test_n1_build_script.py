"""R27-N1: the end-to-end script with every outside dependency faked (no network, no data/, no PDF library)."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from scripts import n1_build as S

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "n1"
DOC_A, DOC_B = "https://nsearchives.nseindia.com/content/circulars/FAOP43846.pdf", "https://nsearchives.nseindia.com/content/circulars/FAOP43881.pdf"
FEED = json.dumps({"data": [
    {"cirDate": "20200313", "circDepartment": "F&O", "sub": "Change in the Constituents of Indices", "circFilelink": "https://nsearchives.nseindia.in/content/circulars/FAOP43846.pdf", "circFilename": "FAOP43846.pdf"},
    {"cirDate": "20200316", "circDepartment": "F&O", "sub": "Change in the Constituents of Indices", "circFilelink": "https://nsearchives.nseindia.in/content/circulars/FAOP43881.pdf", "circFilename": "FAOP43881.pdf"}]}).encode()
HDR = "Company Name,Industry,Symbol,Series,ISIN Code\n"
N50 = HDR + "Shree Cement Ltd.,X,SHREECEM,EQ,INE070A01015\nOther Ltd.,X,OTH,EQ,INE111\n"


class Fake(S.Deps):
    def __init__(self, unparsable=False):
        self.calls, self.unparsable = [], unparsable

    def session(self): return object()
    def sleep(self, s): pass
    def now(self): return "2026-12-16T00:00:00+00:00"

    def get(self, session, url):
        self.calls.append(url)
        if "/api/circulars" in url: return FEED
        if url.endswith(".pdf"): return url.rsplit("/", 1)[1].encode()
        return (N50 if url.endswith("ind_nifty50list.csv") else HDR + "Z Ltd.,X,ZZZ,EQ,INE" + url[-12:-4] + "\n").encode()

    def pdf_text(self, raw):
        if self.unparsable: return "garbage"
        return (FIX / (raw.decode().replace(".pdf", "") + ".txt")).read_text(encoding="utf-8")

    def spans(self, start, end):
        return pd.DataFrame([("YESBANK", "INE528G01035", date(2015, 1, 1), date(2020, 3, 19)), ("SHREECEM", "INE070A01015", date(2015, 1, 1), date(2026, 12, 15))],
                            columns=["symbol", "isin", "first_date", "last_date"])


def test_end_to_end_with_fakes_builds_changes_base_and_report(tmp_path):
    out = tmp_path / "v1"
    assert S.run(date(2020, 3, 1), date(2020, 3, 31), out, date(2015, 1, 1), False, Fake()) == 0
    ch, base = pd.read_parquet(out / "changes.parquet"), pd.read_parquet(out / "base.parquet")
    assert sorted(zip(ch["symbol"], ch["action"], ch["isin"])) == [("SHREECEM", "add", "INE070A01015"), ("YESBANK", "remove", "INE528G01035")]
    assert ch["source_url"].str.startswith("https://nsearchives.nseindia.com/").all() and ch["quote"].str.contains("w.e.f.").all()
    b50 = set(base[base["index"] == "Nifty 50"]["isin"])
    assert b50 == {"INE111", "INE528G01035"}                                 # SHREECEM's add undone, YESBANK's removal undone
    rep = json.loads((out / "build_report.json").read_text(encoding="utf-8"))
    assert rep["conflicts"] == [] and rep["unparsed"] == [] and len(rep["undone"]) == 2 and rep["out_of_scope"] == {"NIFTY BANK": 4}
    assert rep["notice_conflicts"] == [] and rep["superseded"] == []                 # 43881 names 43580 and 43846, neither has an in-scope row here
    assert rep["references_without_rows"] == [{"notice_id": "NSE/FAOP/43881", "names_notices_with_no_in_scope_rows_here": ["43580", "43846"]}]
    assert {"notice_id", "supersedes", "superseded_by", "conflict"} <= set(ch.columns) and (ch["superseded_by"] == "").all()
    assert set(rep["lists"]) == set(S.LIST_FILES) and all(len(v["sha256"]) == 64 for v in rep["lists"].values())
    assert not any(u.startswith("https://nsearchives.nseindia.in") for u in Fake().calls)


def test_the_circular_archive_host_is_never_fetched_only_its_approved_twin():
    f = Fake()
    import tempfile
    S.run(date(2020, 3, 1), date(2020, 3, 31), Path(tempfile.mkdtemp()) / "v", date(2015, 1, 1), False, f)
    assert [u for u in f.calls if u.endswith(".pdf")] == [DOC_A, DOC_B]


def test_an_unparsable_document_is_listed_and_the_run_exits_non_zero(tmp_path):
    out = tmp_path / "v"
    assert S.run(date(2020, 3, 1), date(2020, 3, 31), out, date(2015, 1, 1), False, Fake(unparsable=True)) == 1
    rep = json.loads((out / "build_report.json").read_text(encoding="utf-8"))
    assert len(rep["unparsed"]) == 2 and rep["documents"] == []


def test_a_long_range_needs_allow_long_and_an_existing_output_folder_is_never_reused(tmp_path):
    assert S.run(date(2015, 1, 1), date(2020, 1, 1), tmp_path / "v", date(2015, 1, 1), False, Fake()) == 2
    assert not (tmp_path / "v").exists()
    (tmp_path / "used").mkdir()
    (tmp_path / "used" / "x").write_text("1")
    with pytest.raises(FileExistsError):
        S.run(date(2020, 3, 1), date(2020, 3, 31), tmp_path / "used", date(2015, 1, 1), False, Fake())
