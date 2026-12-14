import numpy as np
import pandas as pd
import pytest

from govi.forecast.backtest import run_baselines
from govi.forecast.examples import build_examples
from govi.forecast.intervals import conformal_quantile, empirical_bands, lookup_quantile
from govi.forecast.metrics import metrics
from govi.forecast.splits import walk_forward
from tests.forecast_helpers import random_panel


def test_metrics_on_a_hand_computed_example():
    d = pd.DataFrame({
        "p0":    [100, 100, 100, 100],
        "y":     [110, 90, 100, 120],
        "point": [105, 105, 95, 100],
        "lo90":  [100, 95, 90, 90],
        "hi90":  [120, 115, 110, 110],
    })
    m = metrics(d)
    assert m["mae"] == pytest.approx((5 + 15 + 5 + 20) / 4)
    assert m["mape"] == pytest.approx(100 * (5 / 110 + 15 / 90 + 5 / 100 + 20 / 120) / 4)
    # moved: rows 0, 1, 3; called a move: rows 0, 1 (row 3 predicts no change)
    assert m["direction_calls"] == pytest.approx(100 * 2 / 3)
    assert m["direction_acc"] == pytest.approx(50.0)      # row 0 right (up), row 1 wrong
    assert m["coverage90"] == pytest.approx(50.0)         # rows 0 and 2 inside
    assert m["width90"] == pytest.approx(20.0)
    # interval score: width + 20 * miss; misses 5 (row 1) and 10 (row 3)
    scores = np.array([20, 20 + 20 * 5, 20, 20 + 20 * 10]) / np.array([110, 90, 100, 120])
    assert m["interval_score_pct90"] == pytest.approx(100 * scores.mean())
    assert "coverage50" not in m                          # only levels that are present


def test_naive_has_no_direction_accuracy():
    d = pd.DataFrame({"p0": [100, 100], "y": [110, 90], "point": [100, 100]})
    m = metrics(d)
    assert np.isnan(m["direction_acc"]) and m["direction_calls"] == 0


def test_conformal_quantile_is_conservative_for_small_samples():
    x = np.arange(1, 11, dtype=float)       # 10 values
    assert conformal_quantile(x, 0.95) == 10  # ceil(11 * 0.95) / 10 -> top value
    assert conformal_quantile(x, 0.05) == 1
    big = np.arange(1, 1001, dtype=float)
    assert conformal_quantile(big, 0.95) == pytest.approx(951, abs=1)


def test_lookup_falls_back_from_series_to_crop_to_horizon():
    hist = pd.DataFrame({"commodity": ["A"] * 40 + ["B"] * 5, "variety": "",
                         "market": ["m1"] * 40 + ["m2"] * 5, "h": 1})
    vals = pd.Series([1.0] * 40 + [9.0] * 5)
    query = pd.DataFrame({"commodity": ["A", "B", "C"], "variety": "",
                          "market": ["m1", "m2", "m9"], "h": 1})
    q = lookup_quantile(hist, vals, query, 0.5, min_n=30)
    assert q.tolist()[0] == 1.0          # series level: 40 values
    assert q.tolist()[1] == 1.0          # B has 5 values: falls back to all of h=1
    assert q.tolist()[2] == 1.0


def test_empirical_bands_cover_about_the_stated_share_of_new_data():
    rng = np.random.default_rng(1)
    def frame(n):
        return pd.DataFrame({"commodity": "A", "variety": "", "market": "m", "h": 1,
                             "y": 100 * np.exp(rng.normal(0, 0.1, n))})
    hist, new = frame(2000), frame(20000)
    b = empirical_bands(hist, pd.Series(100.0, index=hist.index), new,
                        pd.Series(100.0, index=new.index))
    for c in (50, 80, 90):
        cover = 100 * ((new["y"] >= b[f"lo{c}"]) & (new["y"] <= b[f"hi{c}"])).mean()
        assert c - 2.5 <= cover <= c + 2.5, (c, cover)
        assert (b[f"hi{c}"] - b[f"lo{c}"] > 0).all()
    assert (b["hi50"] < b["hi80"]).all() and (b["hi80"] < b["hi90"]).all()


def test_baseline_intervals_ignore_labels_not_yet_published():
    panel = random_panel(n_days=800)
    ex = build_examples(panel, lag_days=1)
    folds = walk_forward(pd.Timestamp("2023-07-01"), pd.Timestamp("2023-12-31"), lag_days=1)
    a = run_baselines(ex, panel, folds)
    # scramble every label not yet published at the first fold's start
    unknown = ex["target_date"] > folds[0].known_until
    ex2 = ex.assign(y=ex["y"].where(~unknown, ex["y"] * 3))
    b = run_baselines(ex2, panel, folds[:1])
    first = a[a["fold"] == folds[0].test_start].reset_index(drop=True)
    cols = ["lo50", "hi50", "lo80", "hi80", "lo90", "hi90"]
    pd.testing.assert_frame_equal(first[cols], b[cols].reset_index(drop=True))


def _preds(rng, n_days, model_scale):
    """Naive errors are random; the model's are the same errors shuffled and scaled."""
    days = pd.date_range("2025-01-01", periods=n_days)
    naive_e = rng.normal(0, 0.10, n_days)
    errs = {"lgbm": rng.permutation(naive_e) * model_scale, "naive": naive_e,
            "history_spread": naive_e}
    rows = []
    for method, e in errs.items():
        rows.append(pd.DataFrame({"commodity": "A", "variety": "", "market": "m", "h": 1,
                                  "issue_date": days, "y": 100.0, "p0": 100.0,
                                  "point": 100 * np.exp(e), "method": method,
                                  "lo90": 80.0, "hi90": 120.0}))
    return pd.concat(rows, ignore_index=True)


def test_skill_is_the_share_of_naive_error_removed_with_a_bootstrap_ci():
    from govi.forecast.results import skill_table
    t = skill_table(_preds(np.random.default_rng(0), 365, 0.5))
    r = t.iloc[0]
    assert 0.45 < r["skill"] < 0.55
    assert r["skill_lo"] < r["skill"] < r["skill_hi"]
    assert r["verdict"] == "clear gain"
    same = skill_table(_preds(np.random.default_rng(1), 365, 1.0)).iloc[0]
    assert same["skill_lo"] < 0 < same["skill_hi"] and same["verdict"] == "no reliable gain"
