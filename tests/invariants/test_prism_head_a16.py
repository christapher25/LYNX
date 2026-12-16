"""R27-P3, A1.6: N14 label maturity, truncation, no LLM/KG/regime in the decision path, no zero-filled candidates. Synthetic only."""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

try:                                         # CI has no torch: collect, and skip every test by name
    import torch
    from prism import head_features as H, head_train as T, rgat as G
    from prism.model import PrismEncoder
except ImportError:
    torch = H = T = G = PrismEncoder = None

pytestmark = pytest.mark.skipif(torch is None, reason="torch is not installed (CI installs requirements/base.txt only)")
ROOT = Path(__file__).resolve().parents[2]
SESS = [d.date() for d in pd.bdate_range("2018-01-01", "2024-12-31")]


def test_n14_a_date_trains_only_if_its_label_matured_strictly_before_the_test_start_minus_the_embargo():
    test_start = date(2023, 1, 2)
    i = SESS.index(test_start)
    limit = SESS[i - 60]
    for h in (1, 5, 20):
        ok = T.matured_dates(SESS, h, SESS, test_start)
        assert ok and all(SESS[SESS.index(d) + h] < limit for d in ok)
        late = SESS[SESS.index(ok[-1]) + 1]                                                    # the next date: its label matures at or after the limit
        assert late not in ok and SESS[SESS.index(late) + h] >= limit
    assert T.matured_dates([SESS[-1]], 5, SESS, date(2024, 12, 31)) == []                  # a label beyond the calendar is not matured
    with pytest.raises(ValueError, match="not a session"):
        T.matured_dates([date(2023, 1, 1)], 5, SESS, test_start)
    with pytest.raises(ValueError, match="too short"):
        T.matured_dates([SESS[0]], 5, SESS, SESS[10])


def test_scores_at_T_are_identical_with_future_rows_appended():
    """End to end: encoder -> z -> x -> R-GAT head. Rows after T (changed or appended) change nothing about the score at T."""
    from prism import corpus
    torch.manual_seed(0)
    enc = PrismEncoder()
    rng = np.random.default_rng(0)
    n = 450
    d = (np.datetime64("2019-01-01") + np.arange(n)).astype("datetime64[D]")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    s = corpus.build_series(d, c * 0.999, c * 1.01, c * 0.99, c, rng.integers(1000, 5000, n).astype(float), name="S0")
    v = s.values.copy()
    v[301:] = rng.normal(0, 5, v[301:].shape)
    s2 = corpus.Series(s.name, v, s.dates)
    T = pd.Timestamp(s.dates[300])
    imp = H.fit_imputer(pd.DataFrame({"a": [1.0, 2.0, 3.0]}), ["a"])
    head = G.HeadModel(256 + 2, ("same_sector",), ridge_coef=np.random.default_rng(1).normal(size=258)).eval()
    with torch.no_grad():
        head.graph_out.weight.normal_()
    scores = []
    for ser in (s, s2):
        z, ok = H.encode_z(enc, {"S0": ser}, [("S0", T)])
        x, _ = H.build_x(z, ok, pd.DataFrame({"a": [2.0]}), imp)
        scores.append(head(torch.from_numpy(x), {"same_sector": torch.zeros(2, 0, dtype=torch.long)}).detach())
    torch.testing.assert_close(scores[0], scores[1], atol=0, rtol=0)


def _imports_of(path: Path) -> set:
    return set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", path.read_text(encoding="utf-8"), re.M))


def test_the_head_modules_import_no_llm_kg_or_regime_code_and_use_no_event_features():
    files = [ROOT / "prism" / f for f in ("head_features.py", "head_train.py", "rgat.py")] + [ROOT / "scripts" / "prism_head.py"]
    banned = re.compile(r"(^|\.)(llm|kg|regime|vanta|hmm|events?)($|\.)", re.I)
    for f in files:
        bad = {m for m in _imports_of(f) if banned.search(m)}
        assert not bad, (f.name, bad)
    code = "import sys; import prism.head_features, prism.head_train, prism.rgat; " \
           "bad = [m for m in sys.modules if m.split('.')[0] in ('llm','kg','regime','vanta')]; print(bad)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr


def test_scores_are_identical_when_the_llm_and_kg_modules_cannot_be_imported(tmp_path):
    (tmp_path / "kg.py").write_text("raise ImportError('blocked')\n")
    (tmp_path / "llm.py").write_text("raise ImportError('blocked')\n")
    code = ("import torch, numpy as np; from prism import rgat as G; torch.manual_seed(0);"
            "m = G.HeadModel(8, ('same_sector',), ridge_coef=np.arange(8.)).eval();"
            "x = torch.arange(40.).reshape(5, 8) / 10; e = {'same_sector': torch.tensor([[0, 1], [1, 2]])};"
            "print(m(x, e).detach().tolist())")
    env_a, env_b = dict(__import__("os").environ), dict(__import__("os").environ, PYTHONPATH=str(tmp_path))
    a = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env_a)
    b = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env_b)
    assert a.returncode == 0 and a.stdout == b.stdout and a.stdout.strip()


def test_no_regime_gating_in_the_scores_and_the_feature_columns_carry_no_event_or_regime_names():
    src = (ROOT / "prism" / "head_features.py").read_text(encoding="utf-8") + (ROOT / "prism" / "rgat.py").read_text(encoding="utf-8")
    assert not re.search(r"regime|gating|event_|llm|sentiment", src, re.I)


def test_a_candidate_without_a_full_window_is_absent_never_zero_filled():
    imp = H.fit_imputer(pd.DataFrame({"a": [1.0, 2.0, 3.0]}), ["a"])
    z = np.full((3, 256), np.nan, np.float32); z[0], z[2] = 1.0, 2.0
    x, keep = H.build_x(z, np.array([True, False, True]), pd.DataFrame({"a": [1.0, 2.0, 3.0]}), imp)
    assert list(keep) == [True, False, True] and x.shape[0] == 2 and np.isfinite(x).all() and (x[:, :256] != 0).all()
