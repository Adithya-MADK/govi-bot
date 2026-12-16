"""Feature pipeline: correct values and, above all, no look-ahead."""

import numpy as np
import pandas as pd
import pytest

from govi.forecast.backtest import run_model
from govi.forecast.examples import build_examples
from govi.forecast.features import build_features, columns, group_of
from govi.forecast.splits import walk_forward
from tests.forecast_helpers import random_panel, random_weather


@pytest.fixture(scope="module")
def data():
    panel, weather = random_panel(n_days=700), random_weather(n_days=700)
    ex = build_examples(panel, lag_days=1)
    return panel, weather, ex, build_features(ex, panel, weather)


def test_every_feature_belongs_to_a_group(data):
    *_, X = data
    groups = {group_of(c) for c in X.columns}
    assert groups == {"base", "own", "cross", "calendar", "weather"}
    assert not any(group_of(c) == "weather" for c in columns(X, drop=("weather",)))


@pytest.mark.parametrize("lag", [0, 1])
def test_no_lookahead_in_any_feature(lag):
    """Rewrite every price and every rainfall dated after the cutoff of issue date T: all
    features of the rows issued on T must stay identical."""
    panel, weather = random_panel(n_days=400), random_weather(n_days=400)
    ex = build_examples(panel, lag_days=lag)
    X = build_features(ex, panel, weather)
    for t in sorted(ex["issue_date"].unique())[60::70]:
        cutoff = pd.Timestamp(t) - pd.Timedelta(days=lag)
        p2 = panel.copy()
        fut = p2["date"] > cutoff
        p2.loc[fut, ["mid", "lo", "hi"]] *= 5
        w2 = weather.assign(rain_mm=weather["rain_mm"].where(weather["date"] <= cutoff, 999.0))
        ex2 = build_examples(p2, lag_days=lag)
        X2 = build_features(ex2, p2, w2)
        a = X[(ex["issue_date"] == t).to_numpy()].reset_index(drop=True)
        b = X2[(ex2["issue_date"] == t).to_numpy()].reset_index(drop=True)
        assert len(a) > 0
        pd.testing.assert_frame_equal(a, b)


def test_own_and_cross_market_values(data):
    panel, _, ex, X = data
    i = ex.index[(ex["market"] == "Dambulla") & (ex["commodity"] == "Carrot")
                 & (ex["h"] == 1)][200]
    row, cutoff = ex.loc[i], ex.loc[i, "cutoff"]
    s = panel[(panel["market"] == "Dambulla") & (panel["commodity"] == "Carrot")
              & (panel["date"] <= cutoff)].sort_values("date")
    assert X.loc[i, "log_p0"] == pytest.approx(np.log(s["mid"].iloc[-1]), rel=1e-6)
    assert X.loc[i, "own_r1"] == pytest.approx(np.log(s["mid"].iloc[-1] / s["mid"].iloc[-2]),
                                               abs=1e-5)
    assert np.isnan(X.loc[i, "x_dambulla_dev"])            # own market is not a cross feature
    o = panel[(panel["market"] == "Meegoda") & (panel["commodity"] == "Carrot")
              & (panel["date"] <= cutoff) & (panel["date"] >= cutoff - pd.Timedelta(days=3))]
    if len(o):
        expect = np.log(o.sort_values("date")["mid"].iloc[-1] / row["p0"])
        assert X.loc[i, "x_meegoda_dev"] == pytest.approx(expect, abs=1e-5)
    else:
        assert np.isnan(X.loc[i, "x_meegoda_dev"])


def test_rainfall_sums_end_at_the_cutoff(data):
    _, weather, ex, X = data
    i = ex.index[300]
    c = ex.loc[i, "cutoff"]
    w = weather[(weather["location"] == "Nuwara Eliya")]
    last7 = w[(w["date"] > c - pd.Timedelta(days=7)) & (w["date"] <= c)]["rain_mm"].sum()
    assert X.loc[i, "w_nuwara_eliya_rain7"] == pytest.approx(last7, rel=1e-5)
    lag30 = w[(w["date"] > c - pd.Timedelta(days=60)) & (w["date"] <= c - pd.Timedelta(days=30))]
    assert X.loc[i, "w_nuwara_eliya_rain30_lag30"] == pytest.approx(lag30["rain_mm"].sum(),
                                                                     rel=1e-5)


def test_model_forecasts_ignore_labels_not_yet_published(data):
    """Scramble every label not yet published when the fold starts: the fold's point forecasts
    and the first issue day's ranges must not change. Later days may use labels published since,
    so their ranges do change."""
    panel, weather, ex, X = data
    folds = walk_forward(pd.Timestamp("2023-07-01"), pd.Timestamp("2023-09-30"), lag_days=1)
    kw = {"params": {"min_data_in_leaf": 20, "num_threads": 1, "deterministic": True},
          "rounds": 20}
    a, _ = run_model(ex, X, folds, **kw)
    unknown = ex["target_date"] > folds[0].known_until
    ex2 = ex.assign(y=ex["y"].where(~unknown, ex["y"] * 4))
    b, _ = run_model(ex2, X, folds, **kw)
    pd.testing.assert_series_equal(a["point"], b["point"])
    day1 = (a["issue_date"] == a["issue_date"].min()).to_numpy()
    assert day1.sum() > 0 and a["issue_date"].min() == folds[0].test_start
    cols = ["lo50", "hi50", "lo80", "hi80", "lo90", "hi90"]
    pd.testing.assert_frame_equal(a.loc[day1, cols], b.loc[day1, cols])
    assert not a.loc[~day1, cols].equals(b.loc[~day1, cols])   # later days do learn
