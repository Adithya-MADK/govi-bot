"""Leakage checks on the real data (the unit tests do the same on synthetic panels).

1. Scrambled targets: re-run the walk-forward model with the training labels shuffled in every
   fold. Features then say nothing about the target, so a clean pipeline cannot beat the naive
   forecast. Real skill that survives scrambling would mean the future reaches the forecast by
   another route (the evaluation, the test rows' features, the calibration).
2. Truncation: for a few cutoff dates, rebuild the features from a copy of the data with every
   price and weather row after the cutoff deleted. They must equal the features in the backtest.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from govi.forecast import model as gbm
from govi.forecast.backtest import run_baselines, run_model
from govi.forecast.features import CATEGORICAL, build_features
from govi.forecast.splits import walk_forward

SCRAMBLED = "lgbm-scrambled"
CHECK_CUTOFFS = ("2016-03-10", "2018-07-02", "2020-11-16", "2022-04-12", "2023-09-20",
                 "2025-02-05", "2025-12-24", "2026-11-30")


def scrambled_backtest(panel: pd.DataFrame, ex: pd.DataFrame, X: pd.DataFrame,
                       start: pd.Timestamp, end: pd.Timestamp, lag_days: int,
                       seed: int = 11) -> pd.DataFrame:
    """Baselines plus the chosen model trained on shuffled labels, over the period's folds."""
    folds = walk_forward(start, end, lag_days)
    base = run_baselines(ex, panel, folds)
    base = base[base["method"].isin(["naive", "history_spread"])]
    p, _ = run_model(ex, X, folds, SCRAMBLED, scramble_seed=seed, **gbm.CHOSEN)
    return pd.concat([base, p], ignore_index=True)


def truncation_check(ex: pd.DataFrame, X: pd.DataFrame, panel: pd.DataFrame,
                     weather: pd.DataFrame, cutoffs=CHECK_CUTOFFS) -> pd.DataFrame:
    """One row per cutoff: rows checked and the number of feature values that differ when
    everything after the cutoff is deleted (0 means no look-ahead)."""
    rows = []
    for c in pd.to_datetime(list(cutoffs)):
        c = ex.loc[ex["cutoff"] >= c, "cutoff"].min()  # nearest cutoff that exists
        sel = (ex["cutoff"] == c).to_numpy()
        e = ex[sel]
        Xt = build_features(e, panel[panel["date"] <= c], weather[weather["date"] <= c])
        Xf = X[sel]
        # a market with no data yet gets no column; the full build has it as all-missing
        Xt = Xt.reindex(columns=Xf.columns)
        bad, worst = 0, ""
        for col in Xf.columns:
            a, b = Xf[col], Xt[col].set_axis(Xf.index)
            if col in CATEGORICAL:
                diff = a.astype(str).to_numpy() != b.astype(str).to_numpy()
            else:
                a, b = a.to_numpy(dtype="float64"), b.to_numpy(dtype="float64")
                diff = ~(np.isclose(a, b, rtol=1e-6, atol=1e-6, equal_nan=True))
            if diff.any():
                bad += int(diff.sum())
                worst = worst or col
        rows.append({"cutoff": c.date(), "rows": int(sel.sum()), "features": Xf.shape[1],
                     "values_differing": bad, "first_differing_feature": worst})
    return pd.DataFrame(rows)
