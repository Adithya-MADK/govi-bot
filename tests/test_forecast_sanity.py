"""The leakage checks themselves: they must pass on clean data and see real signal vanish."""

import numpy as np
import pandas as pd

from govi.forecast.backtest import run_model
from govi.forecast.examples import build_examples
from govi.forecast.features import build_features
from govi.forecast.sanity import truncation_check
from govi.forecast.splits import walk_forward
from tests.forecast_helpers import random_panel, random_weather

KW = {"params": {"min_data_in_leaf": 20, "num_threads": 1, "deterministic": True}, "rounds": 60}


def mean_reverting_panel(n_days=700, seed=3):
    """Daily changes that undo 70% of the previous change: tomorrow is predictable."""
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp("2022-01-01")
    rows = []
    for m in ("Dambulla", "Meegoda"):
        for c in ("Carrot", "Beans"):
            d, lp = 0.0, np.log(100)
            for day in range(n_days):
                d = -0.7 * d + rng.normal(0, 0.06)
                lp += d
                rows.append((t0 + pd.Timedelta(days=day), m, c, "", float(np.exp(lp))))
    df = pd.DataFrame(rows, columns=["date", "market", "commodity", "variety", "mid"])
    df["lo"], df["hi"] = df["mid"], df["mid"]
    return df


def test_truncation_check_finds_no_difference_on_clean_features():
    panel, weather = random_panel(n_days=500), random_weather(n_days=500)
    ex = build_examples(panel, lag_days=1)
    X = build_features(ex, panel, weather)
    t = truncation_check(ex, X, panel, weather, cutoffs=("2022-06-01", "2023-01-15"))
    assert (t["rows"] > 0).all()
    assert (t["values_differing"] == 0).all()


def test_truncation_check_catches_a_leaky_feature():
    panel, weather = random_panel(n_days=500), random_weather(n_days=500)
    ex = build_examples(panel, lag_days=1)
    X = build_features(ex, panel, weather)
    X["own_r1"] = np.log(ex["y"] / ex["p0"]).astype("float32").to_numpy()   # peeks at the target
    t = truncation_check(ex, X, panel, weather, cutoffs=("2022-06-01",))
    assert t.loc[0, "values_differing"] > 0


def test_scrambled_labels_remove_the_models_edge():
    panel = mean_reverting_panel()
    weather = random_weather(n_days=700)
    ex = build_examples(panel, horizons=(1,), lag_days=0)
    X = build_features(ex, panel, weather)
    folds = walk_forward(pd.Timestamp("2023-07-01"), pd.Timestamp("2023-09-30"), lag_days=0)
    real, _ = run_model(ex, X, folds, **KW)
    scr, _ = run_model(ex, X, folds, scramble_seed=1, **KW)
    mae = lambda p: (p["y"] - p["point"]).abs().mean()  # noqa: E731
    naive = (real["y"] - real["p0"]).abs().mean()
    assert mae(real) < 0.85 * naive       # the signal is real and the model finds it
    assert mae(scr) > 0.97 * naive        # with scrambled labels it is gone
