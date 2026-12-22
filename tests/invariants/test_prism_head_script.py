"""R27-P3: scripts/prism_head.py (synthetic smoke only)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

try:                                         # CI has no torch: collect, and skip every test by name
    import torch  # noqa: F401
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import prism_head as S
except ImportError:
    torch = S = None

pytestmark = pytest.mark.skipif(torch is None, reason="torch is not installed (CI installs requirements/base.txt only)")


def _run(tmp_path, *extra):
    return S.main(["--smoke", "--dates", "4", "--stocks", "12", "--dim", "16", "--epochs", "1", "--device", "cpu",
                   "--out-root", str(tmp_path), "--mlflow-uri", (tmp_path / "mlruns").as_uri(), *extra])


def test_smoke_runs_on_synthetic_data_writes_a_chained_manifest_and_reports_seconds_per_fit(tmp_path, capsys):
    assert _run(tmp_path) == 0
    out = capsys.readouterr().out
    assert "SUMMARY edge_types=same_sector,same_promoter_group,corr_knn models=5 seconds_per_fit=" in out and "peak_vram_MiB=" in out
    run = next((tmp_path / "head_smoke").iterdir())
    rec = json.loads((run / "head_run0.pt.manifest.json").read_text())
    assert rec["edge_types"] == ["corr_knn", "same_promoter_group", "same_sector"] and rec["parent_manifest"] == "encoder_synthetic.pt.manifest.json"


def test_a_real_fold_is_refused_even_with_i_am_lead(tmp_path, capsys):
    assert S.main(["--i-am-lead", "--out-root", str(tmp_path)]) == 2
    assert "only --smoke" in capsys.readouterr().err and not list(tmp_path.iterdir())


@pytest.mark.parametrize("types", ["same_sector,bogus", "", "same_sector,same_sector"])
def test_unknown_empty_or_duplicate_edge_types_are_refused(tmp_path, capsys, types):
    assert S.main(["--smoke", "--edge-types", types, "--device", "cpu", "--out-root", str(tmp_path)]) == 2
    assert not list(tmp_path.iterdir())


def test_the_edge_types_named_are_exactly_the_edge_types_used_the_fourth_is_added_only_when_named(tmp_path, capsys):
    assert _run(tmp_path, "--edge-types", "same_sector,index_comembership") == 0
    run = next((tmp_path / "head_smoke").iterdir())
    assert json.loads((run / "head_run0.pt.manifest.json").read_text())["edge_types"] == ["index_comembership", "same_sector"]


def test_the_script_sets_the_workspace_variable_records_both_settings_and_puts_the_environment_back(tmp_path, monkeypatch):
    import os
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", "x")
    monkeypatch.delenv("CUBLAS_WORKSPACE_CONFIG")
    assert _run(tmp_path) == 0
    assert "CUBLAS_WORKSPACE_CONFIG" not in os.environ
    run = next((tmp_path / "head_smoke").iterdir())
    rec = json.loads((run / "head_run0.pt.manifest.json").read_text())
    assert rec["deterministic_algorithms"] is True and rec["cublas_workspace_config"] == ":4096:8"
