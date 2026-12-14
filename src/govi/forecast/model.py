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
# settings used by `govi backtest` and `govi train`; chosen with `govi tune` on 2022-24 only
CHOSEN: dict = {"params": {}, "rounds": N_ROUNDS, "schemes": ("crop_vol",)}


def target(ex: pd.DataFrame) -> np.ndarray:
    return np.log(ex["y"].to_numpy() / ex["p0"].to_numpy())


def fit(X: pd.DataFrame, z: np.ndarray, params: dict | None = None,
        rounds: int = N_ROUNDS) -> lgb.Booster:
    cats = [c for c in CATEGORICAL if c in X.columns]
    ds = lgb.Dataset(X, label=z, categorical_feature=cats, free_raw_data=True)
    return lgb.train({**PARAMS, **(params or {})}, ds, num_boost_round=rounds)


def predict(model: lgb.Booster, X: pd.DataFrame) -> np.ndarray:
    return model.predict(X[model.feature_name()])
