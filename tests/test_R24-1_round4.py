"""R24-1 round 4 (TESTER's re-review, LEAD's order). (1) The real calendar is built from bhavcopy FILES, so it never holds Monday before Monday's
file lands: future sessions come from a committed holiday list per year (docs/vanta/nse_holidays_<year>.json); decide and go-live refuse,
writing nothing, when the year's file is missing, malformed, still "TO FILL", or does not cover the date needed. (2) decide and mature settle a
pending file left by a crash first. (3) go-live refuses a date more than 60 days after today's IST date. Holidays are never invented here."""
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

import config
from vanta import forward_log as fl

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = _load("r24_core_r4", "test_R24-1_forward_log.py")
C = _load("r24_cli_r4", "test_R24-1_cli.py")
FILES_THROUGH_FRIDAY = pd.bdate_range("2026-12-01", "2027-01-08")           # what trading_sessions() holds on Sunday: files up to Friday


def write_year(folder, year=2027, holidays=(), special=(), source="NSE circular NSE/CMTR/00000 (test)"):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"nse_holidays_{year}.json").write_text(json.dumps(dict(year=year, source=source, holidays=list(holidays),
                                                                       special_sessions=list(special))), encoding="utf-8")
    return lambda y: folder / f"nse_holidays_{y}.json"


class FilesProvider(A.FakeProvider):
    """sessions(upto) = files up to the newest one plus the holiday-list extension, as the real provider does."""

    def __init__(self, path_for, base=FILES_THROUGH_FRIDAY, **kw):
        super().__init__(**kw)
        self.base, self.path_for = base, path_for

    def sessions(self, upto=None):
        return fl.extend_calendar(self.base, upto, self.path_for) if upto is not None else self.base


def snap(root):
    return {p: p.read_bytes() for p in Path(root).rglob("*") if p.is_file()} if Path(root).exists() else {}


def decide_with(w, provider, clock):
    w["clock"].set(clock)
    return fl.decide(A.T, log=w["log"], provider=provider, models=w["store"], calibration=w["cal"])


# ---------------------------------------------------------------------------------------------------------------- (1) the calendar
def test_files_through_friday_give_the_real_monday_deadline(tmp_path):
    w = A.make_world(tmp_path)
    prov = FilesProvider(write_year(tmp_path / "h"))
    block = decide_with(w, prov, "2027-01-10 20:00:00")                                # Sunday evening
    assert block["kind"] == "decision" and block["week"] == "2027-01-08"
    w2 = A.make_world(tmp_path / "w2")
    with pytest.raises(fl.LateRefused):
        decide_with(w2, FilesProvider(write_year(tmp_path / "h")), "2027-01-11 09:00:01")   # Monday 09:00:01 IST


def test_a_monday_holiday_moves_the_deadline_to_tuesday(tmp_path):
    path_for = write_year(tmp_path / "h", holidays=["2027-01-11"])
    w = A.make_world(tmp_path)
    assert decide_with(w, FilesProvider(path_for), "2027-01-11 12:00:00")["kind"] == "decision"     # Monday noon is still in time
    w2 = A.make_world(tmp_path / "w2")
    with pytest.raises(fl.LateRefused):
        decide_with(w2, FilesProvider(path_for), "2027-01-12 09:00:01")
    assert A.after_go_live(w2["log"])[-1]["kind"] == "missed"


def test_a_special_session_is_added_and_a_holiday_removed():
    path_for = lambda y: None
    base = pd.bdate_range("2026-12-01", "2027-01-08")
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        pf = write_year(d, holidays=["2027-01-12"], special=["2027-01-16"])            # a Tuesday holiday and a Saturday session
        cal = fl.extend_calendar(base, pd.Timestamp("2027-01-20"), pf)
    assert pd.Timestamp("2027-01-11") in cal and pd.Timestamp("2027-01-12") not in cal and pd.Timestamp("2027-01-16") in cal
    assert pd.Timestamp("2027-01-09") not in cal and list(cal[cal <= base[-1]]) == list(base) and path_for(2027) is None


def test_no_file_is_read_when_the_calendar_already_covers_the_date(tmp_path):
    def boom(y):
        raise AssertionError("a holiday file was read")
    assert list(fl.extend_calendar(FILES_THROUGH_FRIDAY, pd.Timestamp("2027-01-08"), boom)) == list(FILES_THROUGH_FRIDAY)


@pytest.mark.parametrize("what", ["missing", "to_fill", "malformed", "wrong_year", "holiday_outside_year", "no_source", "bad_date"])
def test_a_missing_or_unusable_year_refuses_decide_and_writes_no_missed(tmp_path, what):
    folder = tmp_path / "h"
    if what == "to_fill":
        path_for = write_year(folder, source="TO FILL")
    elif what == "no_source":
        path_for = write_year(folder, source="")
    elif what == "wrong_year":
        path_for = write_year(folder, year=2026)
        (folder / "nse_holidays_2027.json").write_text((folder / "nse_holidays_2026.json").read_text(encoding="utf-8"), encoding="utf-8")
    elif what == "holiday_outside_year":
        path_for = write_year(folder, holidays=["2028-01-26"])
    elif what == "bad_date":
        path_for = write_year(folder, holidays=["not-a-date"])
    elif what == "malformed":
        folder.mkdir()
        (folder / "nse_holidays_2027.json").write_text("{not json", encoding="utf-8")
        path_for = lambda y: folder / f"nse_holidays_{y}.json"
    else:
        folder.mkdir()
        path_for = lambda y: folder / f"nse_holidays_{y}.json"
    w = A.make_world(tmp_path)
    before = snap(tmp_path / "log")
    with pytest.raises(fl.Refused) as exc:
        decide_with(w, FilesProvider(path_for), "2027-03-01 12:00:00")                  # far past any deadline: still no MISSED
    assert not isinstance(exc.value, fl.LateRefused) and snap(tmp_path / "log") == before


def test_an_unfilled_2027_template_refuses_decide_and_go_live_and_writes_nothing(tmp_path, monkeypatch):
    lists = tmp_path / "h"
    lists.mkdir()
    (lists / "nse_holidays_2027.json").write_text(json.dumps({"year": 2027, "source": "TO FILL", "holidays": [], "special_sessions": []}),
                                                  encoding="utf-8")
    monkeypatch.setattr(config, "nse_holidays_path", lambda y: lists / f"nse_holidays_{int(y)}.json")
    with pytest.raises(fl.Refused, match="TO FILL"):
        fl.extend_calendar(FILES_THROUGH_FRIDAY, pd.Timestamp("2027-01-20"), config.nse_holidays_path)
    w = A.make_world(tmp_path / "w")
    before = snap(tmp_path / "w" / "log")
    with pytest.raises(fl.Refused, match="TO FILL"):
        decide_with(w, FilesProvider(config.nse_holidays_path), "2027-01-10 20:00:00")
    assert snap(tmp_path / "w" / "log") == before
    cli = C._cli()
    args = ["--root", str(tmp_path / "log"), "go-live", "--date", "2027-01-11"]
    assert cli.main(args, provider=FilesProvider(config.nse_holidays_path), clock=A.Clock("2027-01-10 10:00:00"), guard=None) == 2
    assert not (tmp_path / "log").exists()


def test_the_committed_2027_file_is_filled_and_1_january_is_a_session():
    path = config.nse_holidays_path(2027)
    assert path == ROOT / "docs" / "vanta" / "nse_holidays_2027.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["year"] == 2027 and data["source"].strip() and data["source"].strip().upper() != "TO FILL"
    days = [pd.Timestamp(d) for d in data["holidays"]]
    assert days and len(days) == len(set(days))
    assert all(d.year == 2027 and d.weekday() < 5 for d in days), [str(d.date()) for d in days if d.weekday() >= 5]
    holidays, special = fl.load_holidays(path)                                        # loads: not missing, malformed or unfilled
    assert holidays == set(days) and special == {pd.Timestamp(d) for d in data["special_sessions"]}
    calendar = fl.extend_calendar(pd.bdate_range("2026-12-28", "2026-12-31"), pd.Timestamp("2027-01-08"), config.nse_holidays_path)
    assert pd.Timestamp("2027-01-01") in calendar


def test_go_live_refuses_when_the_year_is_unusable_and_writes_nothing(tmp_path):
    cli = C._cli()
    clock = A.Clock("2027-01-10 10:00:00")
    base = ["--root", str(tmp_path / "log")]
    prov = FilesProvider(write_year(tmp_path / "h", source="TO FILL"))
    assert cli.main([*base, "go-live", "--date", "2027-01-11"], provider=prov, clock=clock, guard=None) == 2
    assert not (tmp_path / "log").exists()
    prov = FilesProvider(write_year(tmp_path / "h2"))
    assert cli.main([*base, "go-live", "--date", "2027-01-11"], provider=prov, clock=clock, guard=None) == 0


def test_the_real_provider_extends_its_file_days_with_the_committed_holiday_list(tmp_path, monkeypatch):
    cli = C._cli()
    path_for = write_year(tmp_path / "h", holidays=["2027-01-11"])
    monkeypatch.setattr(config, "nse_holidays_path", path_for)
    prov = cli.M4Provider(work_dir=tmp_path / "work")
    prov._sessions = FILES_THROUGH_FRIDAY
    assert list(prov.sessions()) == list(FILES_THROUGH_FRIDAY)                          # no argument: the file days, as before
    ext = prov.sessions(upto=pd.Timestamp("2027-01-14"))
    assert pd.Timestamp("2027-01-11") not in ext and pd.Timestamp("2027-01-12") in ext
    monkeypatch.setattr(config, "nse_holidays_path", lambda y: tmp_path / "nowhere.json")
    with pytest.raises(fl.Refused):
        prov.sessions(upto=pd.Timestamp("2027-01-14"))


def test_decide_auto_picks_friday_from_the_extended_calendar(tmp_path):
    cli = C._cli()
    w = A.make_world(tmp_path)
    w["clock"].set("2027-01-10 12:00:00")
    base = ["--root", str(tmp_path / "log"), "--models", str(tmp_path / "models"), "--calibration", str(tmp_path / "cal")]
    code = cli.main([*base, "decide", "--auto"], provider=FilesProvider(write_year(tmp_path / "h")), loader=A.load_linear, cols=A.COLS,
                    clock=w["clock"], guard=None)
    assert code == 0 and [b["week"] for b in A.after_go_live(w["log"])] == ["2027-01-08"]


# ---------------------------------------------------------------------------------------------------------------- (2) settle first
def crashed_decision(tmp_path, monkeypatch):
    w = A.make_world(tmp_path)
    real = fl.ForwardLog._promote
    monkeypatch.setattr(fl.ForwardLog, "_promote", lambda self, names: (_ for _ in ()).throw(RuntimeError("power cut")))
    with pytest.raises(RuntimeError):
        A.run_decide(w)
    monkeypatch.setattr(fl.ForwardLog, "_promote", real)
    return w


def test_decide_completes_a_pending_decision_left_by_a_crash_instead_of_failing(tmp_path, monkeypatch):
    w = crashed_decision(tmp_path, monkeypatch)
    w["clock"].set("2027-01-16 12:00:00")
    nxt = pd.Timestamp("2027-01-15")
    block = fl.decide(nxt, log=w["log"], provider=A.FakeProvider(last_price=nxt), models=w["store"], calibration=w["cal"])
    assert block["week"] == "2027-01-15"
    problems, warnings = w["log"].verify_chain_report()
    assert problems == [] and warnings == []


def test_mature_completes_a_pending_decision_left_by_a_crash(tmp_path, monkeypatch):
    w = crashed_decision(tmp_path, monkeypatch)
    w["clock"].set("2027-03-01 20:00:00")
    fl.mature(w["log"], C.OutcomeProvider())
    problems, warnings = w["log"].verify_chain_report()
    assert problems == [] and warnings == []


def test_a_pending_file_with_a_wrong_hash_gives_refused_not_filenotfounderror(tmp_path, monkeypatch):
    w = crashed_decision(tmp_path, monkeypatch)
    (f,) = list((w["log"].root / "pending").iterdir())
    f.write_bytes(b"tampered")
    w["clock"].set("2027-03-01 20:00:00")
    with pytest.raises(fl.Refused):
        fl.mature(w["log"], C.OutcomeProvider())
    with pytest.raises(fl.Refused):
        fl.decide(A.T, log=w["log"], provider=A.FakeProvider(), models=w["store"], calibration=w["cal"])


# ---------------------------------------------------------------------------------------------------------------- (3) 60 days
def test_go_live_more_than_60_days_ahead_is_refused(tmp_path):
    cal = pd.bdate_range("2026-12-01", "2027-06-30")
    ok = A.mklog(tmp_path / "a", A.Clock("2027-01-04 10:00:00"))
    ok.record_go_live(pd.Timestamp("2027-03-05"), calendar=cal)                         # exactly 60 days after 2027-01-04
    log = A.mklog(tmp_path / "b", A.Clock("2027-01-04 10:00:00"))
    with pytest.raises(fl.Refused, match="60 days"):
        log.record_go_live(pd.Timestamp("2027-03-08"), calendar=cal)                    # a Monday, 63 days after
    assert log.blocks() == []
