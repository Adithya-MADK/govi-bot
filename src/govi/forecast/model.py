"""Global LightGBM model: one model for all crops, markets and both horizons.

It predicts z = log(y / p0), the change from the last known price, so one model can serve a
Rs 60 radish and a Rs 1,500 bean. The point forecast is p0 * exp(z_hat). The default objective
is L1 (absolute error), so z_hat is a median: half the outcomes land above it, half below,
which is what MAE and MAPE reward.
"""

from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd

from govi.forecast.features import CATEGORICAL

PARAMS = {
    "objective": "l1",
    "learning_rate": 0.05,
    "num_leaves": 63,
    "min_data_in_leaf": 200,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "max_bin": 127,
    "verbose": -1,
    "seed": 7,
}
N_ROUNDS = 400
# Settings used by `govi backtest` and `govi train`, chosen on the 2022-24 dev period only
# (`govi tune` and reports/tune_dev_lag1_*.csv):
# - size: 31/63/127 leaves all within 0.15 points of MAPE; 63 leaves x 400 rounds was best or tied.
# - ranges: per crop x horizon x volatility level. One global pool left the worst crop's 90% range
#   covering 64-78%; per crop alone under-covered wild spells (85% at h=1).
# - calibration on the model's own track record, refreshed weekly, with adaptive conformal
#   inference: without it, 7-day coverage drifted down to 87% in 2024; with it, 89.6-90.2% each
#   year, for 90% ranges about 3 points wider.
CHOSEN: dict = {"params": {}, "rounds": N_ROUNDS, "schemes": ("crop_vol",), "adaptive": True}


def target(ex: pd.DataFrame) -> np.ndarray:
    return np.log(ex["y"].to_numpy() / ex["p0"].to_numpy())


def fit(X: pd.DataFrame, z: np.ndarray, params: dict | None = None,
        rounds: int = N_ROUNDS) -> lgb.Booster:
    cats = [c for c in CATEGORICAL if c in X.columns]
    ds = lgb.Dataset(X, label=z, categorical_feature=cats, free_raw_data=True)
    return lgb.train({**PARAMS, **(params or {})}, ds, num_boost_round=rounds)


def predict(model: lgb.Booster, X: pd.DataFrame) -> np.ndarray:
    return model.predict(X[model.feature_name()])
