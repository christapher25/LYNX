"""build_universe says how many yearly snapshots it wrote and how many it left alone (CA-APPLIED-verify finding 1). Synthetic prices only."""
import pandas as pd

from data import build_universe as bu


def test_the_last_line_counts_written_and_skipped_and_existing_files_are_not_touched(tmp_path, monkeypatch):
    days = pd.to_datetime(["2001-06-01", "2002-06-03", "2003-06-02"])
    panel = pd.DataFrame({"SYMBOL": "AAA", "DATE": days, "TURNOVER": 1.0, "ADJ_CLOSE": 1.0})
    monkeypatch.setattr(bu, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(bu, "load_all_adjusted", lambda: panel)
    lines = []

    class Log:
        info = warning = staticmethod(lines.append)

    monkeypatch.setattr(bu, "get_logger", lambda *a: Log)
    (tmp_path / "2002.parquet").write_bytes(b"left alone")
    bu.main()
    assert lines[-1] == "Complete. 1 yearly universe snapshot(s) written, 1 already on disk and left as they are, 1 with no trailing data."
    assert (tmp_path / "2002.parquet").read_bytes() == b"left alone" and (tmp_path / "2003.parquet").exists()
    bu.main()
    assert lines[-1] == "Complete. 0 yearly universe snapshot(s) written, 2 already on disk and left as they are, 1 with no trailing data."
