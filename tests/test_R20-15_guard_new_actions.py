"""R20-15: the history guard counts only NEW actions: usable adjustment_factor and B < ex_date <= L (calendar days), where B is the last
price date on disk when the snapshot was taken and L the last price date at verify time. DerivedChecker's (c) and (d) rebuild the old
state with every action ex_date <= B. snapshot() records B as last_price_date in _index.json; the 2026-12-08 baseline (no such key) takes
it from docs/agent-team/corrections/2026-12-08_guard_baseline.json when created and cutoff match. Anything else fails closed.

The world is the R20-14 baseline built with the production code: SPLT's split ex 2026-10-05 is IN the snapshot (like INTERARCH / TECHM),
BONS has an announced bonus ex 2026-10-20 that is not reached (like SPAL / KAPSTON). The snapshot is taken at B = 2026-10-16."""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data import adjust_prices as ap
from features.blocks import delivery as dl
from scripts import history_guard as hg

ROOT = Path(__file__).resolve().parents[1]
CORRECTION = ROOT / "docs" / "agent-team" / "corrections" / "2026-12-08_guard_baseline.json"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = _load("r20_13_world_r15", "test_R20-13_future_actions.py")
B = pd.Timestamp("2026-10-16")                               # W.ALL[-1]: the last price date at snapshot time
LATER = pd.bdate_range("2026-08-03", "2026-10-30")
BONS_ANNOUNCED = {"BONS": [("2026-10-20", 0.5, "bonus")]}
NEW_DERIVED = hg.NEW_DERIVED


@pytest.fixture
def baseline(tmp_path):
    g = W.G(tmp_path)
    g.events["SPLT"].append(("2026-10-05", 0.2, "split"))
    g.build(W.ALL, extra_actions=BONS_ANNOUNCED)
    g.snapshot()
    return g


def _index(g) -> dict:
    return json.loads((g.out / "_index.json").read_text(encoding="utf-8"))


def _write_index(g, index: dict) -> None:
    (g.out / "_index.json").write_text(json.dumps(index, indent=1, sort_keys=True), encoding="utf-8")


def _wrong_adj(g, sym, col="ADJ_CLOSE", rel=0.05):
    path = g.adjusted / f"{sym}.parquet"
    df = pd.read_parquet(path)
    i = df.index[pd.to_datetime(df["DATE"]) <= pd.Timestamp(W.CUTOFF)][10]
    df.loc[i, col] = df.loc[i, col] * (1 + rel)
    df.to_parquet(path)


def _derived_allowed(rep, sym):
    """Reproduced derived allowances of `sym`. In this world only features_fno's fut_oi moves with the share count (the delivery ratio is
    scale-free over the history rows), so one line per symbol is expected."""
    return [l for l in rep.allowed if l.startswith((f"features_delivery:{sym}", f"features_fno:{sym}")) and "reproduced" in l]


def _no_new_allowance(rep):
    return rep.kinds["new-action adjusted"] == 0 and rep.kinds[NEW_DERIVED] == 0


# ---------------------------------------------------------------------------------------------------------------- snapshot records B
def test_snapshot_writes_the_last_price_date_to_the_index(baseline):
    assert _index(baseline)["last_price_date"] == "2026-10-16"


def test_snapshot_last_price_date_is_the_whole_panels_newest_date_not_a_symbols(tmp_path):
    """B is the newest EQ DATE in the whole bhavcopy panel, as adjust_prices uses."""
    g = W.G(tmp_path)
    g.build(W.ALL)
    g.snapshot()
    assert pd.Timestamp(_index(g)["last_price_date"]) == hg._market_last_date(g.bhav) == W.ALL[-1]


# ---------------------------------------------------------------------------------------------------------------- second action
@pytest.mark.parametrize("kind,factor", [("split", 0.5), ("bonus", 0.5)])
def test_second_action_of_a_stock_whose_first_is_in_the_baseline_is_admitted_once_reached(baseline, kind, factor):
    baseline.events["SPLT"].append(("2026-10-23", factor, kind))
    baseline.build(LATER, extra_actions=BONS_ANNOUNCED)
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert rep.kinds["new-action adjusted"] >= 1
    assert any(l.startswith("features_fno:SPLT") for l in _derived_allowed(rep, "SPLT")), rep.allowed
    assert all("2026-10-23" in l and "2026-10-05" not in l for l in _derived_allowed(rep, "SPLT")), rep.allowed


@pytest.mark.parametrize("kind,factor", [("split", 0.5), ("bonus", 0.5)])
def test_second_action_announced_but_not_reached_admits_nothing(baseline, kind, factor):
    """The second action is in the file but the market has not reached it (L < ex_date): a wrong ADJ_CLOSE of SPLT fails."""
    baseline.build(W.ALL, extra_actions={**BONS_ANNOUNCED, "SPLT": [("2026-10-23", factor, kind)]})
    _wrong_adj(baseline, "SPLT")
    rep = baseline.verify()
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures
    assert _no_new_allowance(rep)


@pytest.mark.parametrize("col,rel", [("ADJ_CLOSE", 0.05), ("ADJ_VOLUME", 0.5)])
def test_wrong_adjusted_value_with_nothing_new_fails_for_a_stock_whose_action_is_in_the_baseline(baseline, col, rel):
    _wrong_adj(baseline, "SPLT", col, rel)
    rep = baseline.verify()
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures
    assert _no_new_allowance(rep)


def test_nothing_new_and_two_more_weeks_passes(baseline):
    baseline.build(W.ALL.append(pd.bdate_range("2026-10-19", "2026-10-19")), extra_actions=BONS_ANNOUNCED)
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert _no_new_allowance(rep)


# ---------------------------------------------------------------------------------------------------------------- announced, not effective
@pytest.mark.parametrize("col,rel", [("ADJ_CLOSE", 0.05), ("ADJ_VOLUME", 0.5)])
def test_announced_not_effective_action_does_not_excuse_a_wrong_adjusted_value(baseline, col, rel):
    _wrong_adj(baseline, "BONS", col, rel)
    rep = baseline.verify()
    assert any(f.startswith("adjusted:BONS") for f in rep.failures), rep.failures
    assert _no_new_allowance(rep)


def test_announced_action_on_its_ex_date_the_correct_change_is_admitted(baseline):
    """L = the ex-date itself (2026-10-20): the bonus is reached, the change is reproduced and admitted."""
    baseline.events["BONS"].append(("2026-10-20", 0.5, "bonus"))
    baseline.build(pd.bdate_range("2026-08-03", "2026-10-20"))
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert rep.kinds["new-action adjusted"] >= 1
    assert any(l.startswith("features_fno:BONS") for l in _derived_allowed(rep, "BONS")), rep.allowed


def test_announced_action_the_day_before_its_ex_date_admits_nothing(baseline):
    baseline.build(pd.bdate_range("2026-08-03", "2026-10-19"), extra_actions=BONS_ANNOUNCED)
    _wrong_adj(baseline, "BONS")
    rep = baseline.verify()
    assert any(f.startswith("adjusted:BONS") for f in rep.failures), rep.failures


# ---------------------------------------------------------------------------------------------------------------- boundaries
def _acts(tmp_path, rows):
    d = tmp_path / "ca"
    d.mkdir(exist_ok=True)
    for sym, ex, f in rows:
        pd.DataFrame({"symbol": [sym], "ex_date": pd.array([ex], dtype="datetime64[ns]"), "action_type": ["split"],
                      "raw_subject": ["s"], "adjustment_factor": pd.array([f], dtype="float64")}).to_parquet(d / f"{sym}.parquet")
    return d


L = pd.Timestamp("2026-10-23")


@pytest.mark.parametrize("ex,new", [
    (B, False),                                            # already in the baseline
    (B + pd.Timedelta(days=1), True),
    (L, True),
    (L + pd.Timedelta(days=1), False),                     # announced, not effective
    (B + pd.Timedelta(hours=15), False),                   # time of day on B: calendar day B, in the baseline
    (L + pd.Timedelta(hours=9, minutes=15), True),         # time of day on L: calendar day L, reached
    (pd.Timestamp(W.CUTOFF) + pd.Timedelta(days=1), False),  # after the cutoff but in the baseline
    (pd.NaT, False),
])
def test_new_action_boundaries(tmp_path, ex, new):
    d = _acts(tmp_path, [("X", ex, 0.5)])
    assert hg.new_action_symbols(d, B, L) == ({"X"} if new else set())


def test_new_action_needs_a_usable_factor(tmp_path):
    d = _acts(tmp_path, [("X", B + pd.Timedelta(days=1), np.nan)])
    assert hg.new_action_symbols(d, B, L) == set()


def test_new_action_symbols_mixed_files(tmp_path):
    d = _acts(tmp_path, [("OLD", B, 0.5), ("NEW", L, 0.5), ("FUT", L + pd.Timedelta(days=1), 0.5), ("NOF", L, np.nan)])
    assert hg.new_action_symbols(d, B, L) == {"NEW"}


# ---------------------------------------------------------------------------------------------------------------- item 3: the correction file
def test_the_committed_correction_file_matches_the_2026_12_08_baseline():
    data = json.loads(CORRECTION.read_text(encoding="utf-8"))
    assert data["created"] == "2026-12-08T14:58:11.828546+00:00"
    assert data["cutoff"] == "2026-09-29"
    assert data["last_price_date"] == "2026-12-07"
    assert hg.BASELINE_CORRECTION == CORRECTION


def _legacy(g, monkeypatch, tmp_path, **override):
    """Turn the snapshot into a 2026-12-08-style baseline: no last_price_date key, B in a correction file."""
    index = _index(g)
    b = index.pop("last_price_date")
    _write_index(g, index)
    corr = {"created": index["created"], "cutoff": index["cutoff"], "last_price_date": b, **override}
    path = tmp_path / "corr.json"
    path.write_text(json.dumps(corr), encoding="utf-8")
    monkeypatch.setattr(hg, "BASELINE_CORRECTION", path)
    return path


def _second_split(g):
    g.events["SPLT"].append(("2026-10-23", 0.5, "split"))
    g.build(LATER, extra_actions=BONS_ANNOUNCED)


def test_legacy_baseline_takes_B_from_a_matching_correction_file(baseline, monkeypatch, tmp_path):
    _legacy(baseline, monkeypatch, tmp_path)
    _second_split(baseline)
    rep = baseline.verify()
    assert rep.failures == [], rep.failures
    assert any(l.startswith("features_fno:SPLT") for l in _derived_allowed(rep, "SPLT")), rep.allowed


def _one_closed_failure(rep):
    lines = [f for f in rep.failures if "last price date" in f]
    assert len(lines) == 1, rep.failures
    assert _no_new_allowance(rep), rep.allowed
    return lines[0]


@pytest.mark.parametrize("field,value", [("created", "2026-12-08T00:00:00+00:00"), ("cutoff", "2026-09-30")])
def test_correction_file_not_matching_the_index_is_not_used(baseline, monkeypatch, tmp_path, field, value):
    _legacy(baseline, monkeypatch, tmp_path, **{field: value})
    _second_split(baseline)
    rep = baseline.verify()
    _one_closed_failure(rep)
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures


# ---------------------------------------------------------------------------------------------------------------- item 4: fail closed
def test_no_key_and_no_correction_file_fails_closed(baseline, monkeypatch, tmp_path):
    index = _index(baseline)
    index.pop("last_price_date")
    _write_index(baseline, index)
    monkeypatch.setattr(hg, "BASELINE_CORRECTION", tmp_path / "absent.json")
    _second_split(baseline)
    rep = baseline.verify()
    _one_closed_failure(rep)
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures


@pytest.mark.parametrize("value", ["not a date", "2026-09-28", "2026-10-31"])
def test_unreadable_or_inconsistent_B_fails_closed(baseline, value):
    """Unreadable, null, B < cutoff, B > L (L = 2026-10-30 here). Never a fallback to the cutoff."""
    index = _index(baseline)
    index["last_price_date"] = value
    _write_index(baseline, index)
    _second_split(baseline)
    rep = baseline.verify()
    _one_closed_failure(rep)
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures


def test_unreadable_correction_file_fails_closed(baseline, monkeypatch, tmp_path):
    path = _legacy(baseline, monkeypatch, tmp_path)
    path.write_text("{not json", encoding="utf-8")
    _second_split(baseline)
    _one_closed_failure(baseline.verify())


def test_unknown_L_fails_closed(baseline):
    """No bhavcopy directory at verify time: L is unknown."""
    _second_split(baseline)
    rep = baseline.verify(raw=False)
    _one_closed_failure(rep)
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures


def test_no_fallback_to_the_cutoff_even_for_the_old_kind_of_new_action(baseline, monkeypatch, tmp_path):
    """Without B, a wrong ADJ_CLOSE of SPLT (post-cutoff action in its file) is NOT admitted as before R20-15."""
    index = _index(baseline)
    index.pop("last_price_date")
    _write_index(baseline, index)
    monkeypatch.setattr(hg, "BASELINE_CORRECTION", tmp_path / "absent.json")
    _wrong_adj(baseline, "SPLT")
    rep = baseline.verify()
    assert any(f.startswith("adjusted:SPLT") for f in rep.failures), rep.failures
    assert _no_new_allowance(rep)


# ---------------------------------------------------------------------------------------------------------------- item 5: late-published action
def _readjust(g):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ap, "BHAVCOPY_DIR", g.bhav)
        mp.setattr(ap, "ACTIONS_DIR", g.actions)
        mp.setattr(ap, "OUTPUT_DIR", g.adjusted)
        mp.setattr(ap, "LOG_DIR", g.logs)
        mp.setattr(dl, "ADJUSTED_PRICES_DIR", g.adjusted)
        ap.main()
        g.build_features()


def test_action_dated_on_or_before_B_published_after_the_snapshot_is_not_new(tmp_path):
    """OTHR really split on 2026-10-12 (raw data moved) but NSE published the action only after the snapshot (B = 2026-10-16). When it
    appears, OTHR's adjusted history changes: that is a changed history for the owner, not a new action."""
    g = W.G(tmp_path)
    g.events["OTHR"].append(("2026-10-12", 0.5, "split"))
    g.build(W.ALL)
    g.events["OTHR"] = []                                  # the action file does not have it yet
    g.write_actions()
    _readjust(g)
    g.snapshot()
    assert _index(g)["last_price_date"] == "2026-10-16"
    g.events["OTHR"].append(("2026-10-12", 0.5, "split"))  # published late
    g.build(W.ALL)
    rep = g.verify()
    assert any(f.startswith("adjusted:OTHR") for f in rep.failures), rep.failures
    assert _no_new_allowance(rep)


# ---------------------------------------------------------------------------------------------------------------- item 4, LEAD's ruling
# B or L unknown (no key and no matching file, null, no bhavcopy directory): the line only when some symbol has a usable-factor action
# with ex_date > cutoff. A value present but wrong (unparseable, B < cutoff, B > L with both known): the line always.
@pytest.fixture
def plain(tmp_path):
    """No symbol has a post-cutoff factor action."""
    g = W.G(tmp_path)
    g.build(W.ALL)
    g.snapshot()
    return g


def _set_b(g, value=..., drop=False):
    index = _index(g)
    if drop:
        index.pop("last_price_date")
    else:
        index["last_price_date"] = value
    _write_index(g, index)


def test_unknown_B_null_with_no_post_cutoff_action_passes(plain):
    _set_b(plain, None)
    rep = plain.verify()
    assert rep.failures == [], rep.failures


def test_unknown_B_no_key_no_file_with_no_post_cutoff_action_passes(plain, monkeypatch, tmp_path):
    _set_b(plain, drop=True)
    monkeypatch.setattr(hg, "BASELINE_CORRECTION", tmp_path / "absent.json")
    assert plain.verify().failures == []


def test_unknown_L_with_no_post_cutoff_action_passes(plain):
    assert plain.verify(raw=False).failures == []


def test_unknown_B_null_with_a_post_cutoff_action_fails_closed(baseline):
    """baseline: SPLT's 2026-10-05 split and BONS's announced bonus are post-cutoff factor actions."""
    _set_b(baseline, None)
    _one_closed_failure(baseline.verify())


@pytest.mark.parametrize("value", ["not a date", "2026-09-28", "2026-10-19"])
def test_wrong_B_always_fails_even_with_no_post_cutoff_action(plain, value):
    """Unparseable; B < cutoff; B > L (L = 2026-10-16 here: price files have disappeared)."""
    _set_b(plain, value)
    _one_closed_failure(plain.verify())


def test_wrong_B_in_a_matching_correction_file_always_fails(plain, monkeypatch, tmp_path):
    _legacy(plain, monkeypatch, tmp_path, last_price_date="2026-09-01")
    _one_closed_failure(plain.verify())


def test_unreadable_correction_file_always_fails(plain, monkeypatch, tmp_path):
    path = _legacy(plain, monkeypatch, tmp_path)
    path.write_text("{not json", encoding="utf-8")
    _one_closed_failure(plain.verify())


def test_correction_file_for_another_snapshot_is_unknown_not_wrong(plain, monkeypatch, tmp_path):
    _legacy(plain, monkeypatch, tmp_path, created="2026-12-08T00:00:00+00:00")
    assert plain.verify().failures == []


def test_wrong_B_with_unknown_L_still_fails(plain):
    _set_b(plain, "2026-09-28")
    _one_closed_failure(plain.verify(raw=False))


# ---------------------------------------------------------------------------------------------------------------- snapshot without a date
def test_snapshot_without_a_bhavcopy_directory_writes_null(tmp_path):
    g = W.G(tmp_path)
    g.build(W.ALL)
    hg.snapshot(W.CUTOFF, g.sources(raw=False))
    assert "last_price_date" in _index(g) and _index(g)["last_price_date"] is None


@pytest.mark.parametrize("how", ["empty", "missing", "no EQ rows"])
def test_snapshot_with_a_bhavcopy_directory_giving_no_date_refuses_and_writes_nothing(tmp_path, how):
    g = W.G(tmp_path)
    g.build(W.ALL)
    for f in g.bhav.glob("*"):
        if how == "no EQ rows":
            df = pd.read_parquet(f)
            df[df["SERIES"] != "EQ"].to_parquet(f)
        else:
            f.unlink()
    if how == "missing":
        g.bhav.rmdir()
    with pytest.raises(ValueError, match="last price date"):
        hg.snapshot(W.CUTOFF, g.sources())
    assert list(g.out.glob("*.json")) == []
    assert hg.main(["snapshot", "--cutoff", W.CUTOFF], sources=g.sources()) == 1
    assert list(g.out.glob("*.json")) == []
