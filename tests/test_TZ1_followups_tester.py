"""TZ-1 follow-ups TESTER: the training window whatever zone the clock speaks, a resume inside it, and the wider checker's edges."""
from datetime import datetime, timedelta, timezone

import pytest

from llm import gates
from scripts import llm_train
from tests.invariants.test_tz1_no_local_clock import local_clock_reads

OK = dict(jobs=lambda: [], ram=lambda: 8, vram=lambda: 6)
CENTRAL = timezone(timedelta(hours=-6))


@pytest.mark.parametrize("zone", [timezone.utc, CENTRAL])
@pytest.mark.parametrize("utc_hm, refused", [((14, 59), False), ((15, 0), True), ((17, 29), True), ((17, 30), False)])
def test_the_window_is_judged_in_ist_whatever_zone_the_clock_is_in(zone, utc_hm, refused):
    now = lambda: datetime(2026, 12, 22, *utc_hm, tzinfo=timezone.utc).astimezone(zone)      # noqa: E731
    if refused:
        with pytest.raises(gates.GateRefused):
            gates.check_gates(real_backend=True, real_training=True, now=now, **OK)
    else:
        gates.check_gates(real_backend=True, real_training=True, now=now, **OK)


def test_the_window_refusal_comes_before_a_resumed_run_is_opened(monkeypatch, capsys, tmp_path):
    from data import ist_clock
    monkeypatch.setattr(ist_clock, "_utcnow", lambda: datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc))
    rc = llm_train.main(["--resume", str(tmp_path / "no-such-run")], import_mlflow=lambda: object())
    assert rc == llm_train.EXIT_REFUSED and "20:30" in capsys.readouterr().err


@pytest.mark.parametrize("source", [
    "import datetime as dt\ndt.datetime.now()", "import datetime\ndatetime.date.fromtimestamp(t)", "import pandas as pd\npd.Timestamp('now', tz=None)",
    "from datetime import date as _d\n_d.fromtimestamp(t)", "def f():\n    from datetime import datetime as when\n    return when.today()",
])
def test_more_local_reads_are_caught(source):
    assert local_clock_reads(source), source


@pytest.mark.parametrize("source", [
    "pd.Timestamp('today', tz='Asia/Kolkata')", "pd.Timestamp(value)", "pd.Timestamp(2026, 1, 1)", "date.fromordinal(1)", "date.fromisoformat('2026-01-01')",
    "from datetime import datetime as dt\ndt.fromtimestamp(t, IST)", "from datetime import timezone as date\ndate.utc", "clock.today()",
])
def test_more_safe_code_is_left_alone(source):
    assert not local_clock_reads(source), source
