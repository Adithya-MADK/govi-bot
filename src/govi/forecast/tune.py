"""Model selection on the 2022-24 dev period only. The 2025-26 test period is never touched here.

Compares a few LightGBM sizes and the three conformal schemes (global, per crop, per crop and
volatility level). The winner is written into model.CHOSEN by hand, with the reason, so the
choice is visible in the code history.
"""

from __future__ import annotations

import pandas as pd

from govi.forecast.backtest import run_model
from govi.forecast.conformal import MONDRIAN
from govi.forecast.splits import DEV_END, DEV_START, walk_forward

CONFIGS = {
    "leaves31_r300": {"params": {"num_leaves": 31}, "rounds": 300},
    "leaves63_r400": {"params": {}, "rounds": 400},
    "leaves127_r600": {"params": {"num_leaves": 127, "min_data_in_leaf": 100}, "rounds": 600},
}


def tune(ex: pd.DataFrame, X: pd.DataFrame, lag_days: int,
         configs: dict = CONFIGS) -> pd.DataFrame:
    folds = walk_forward(DEV_START, DEV_END, lag_days)
    assert folds[-1].test_end <= DEV_END
    out = []
    for name, cfg in configs.items():
        p, _ = run_model(ex, X, folds, name, schemes=tuple(MONDRIAN), **cfg)
        out.append(p)
    return pd.concat(out, ignore_index=True)
