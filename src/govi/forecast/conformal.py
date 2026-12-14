"""Mondrian split-conformal ranges for the model.

Plain split conformal takes the model's errors on a calibration window it was not trained on and
uses their percentiles as the range. That gives the stated coverage *on average*, but volatile
crops (Green Chilli, Tomato) would be under-covered and calm ones (potatoes) over-covered.

Mondrian conformal does the same thing separately inside groups ("Mondrian" after the painter's
blocks): here, per crop x horizon x volatility level. The volatility level is low/mid/high from the
series' last-28-day volatility, cut at that crop's own terciles in the calibration window. So a
crop gets its own band, narrower in a calm month and wider in a wild one. A group with fewer than
MIN_N calibration errors uses the next, coarser group.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from govi.forecast.intervals import bands

VOL_COL = "own_vol_28D"
N_VOL_BINS = 3
CROP = ["commodity", "variety"]
MONDRIAN = {
    "crop_vol": ([*CROP, "h", "vol_bin"], [*CROP, "h"], ["h"]),
    "crop": ([*CROP, "h"], ["h"]),
    "global": (["h"],),
}


def vol_bins(cal: pd.DataFrame, cal_vol: pd.Series, query: pd.DataFrame, query_vol: pd.Series,
             n_bins: int = N_VOL_BINS) -> tuple[np.ndarray, np.ndarray]:
    """Volatility level (0..n_bins-1) for calibration and query rows, cut at each crop's
    quantiles in the calibration rows. Missing volatility goes to the middle level."""
    qs = np.linspace(0, 1, n_bins + 1)[1:-1]
    key_c = cal["commodity"] + "|" + cal["variety"]
    key_q = query["commodity"] + "|" + query["variety"]
    edges = pd.Series(cal_vol.to_numpy()).groupby(key_c.to_numpy()).quantile(qs).unstack()

    def assign(keys: pd.Series, vol: pd.Series) -> np.ndarray:
        e = edges.reindex(keys.to_numpy()).to_numpy()
        v = vol.to_numpy()[:, None]
        b = (v > e).sum(axis=1).astype(float)
        b[np.isnan(vol.to_numpy()) | np.isnan(e).any(axis=1)] = n_bins // 2
        return b.astype(int)

    return assign(key_c, cal_vol), assign(key_q, query_vol)


def mondrian_bands(cal: pd.DataFrame, cal_point: pd.Series, cal_vol: pd.Series,
                   query: pd.DataFrame, query_point: pd.Series, query_vol: pd.Series,
                   scheme: str = "crop_vol") -> pd.DataFrame:
    """lo{c}/hi{c} ranges for query rows from calibration errors log(y / cal_point)."""
    cb, qb = vol_bins(cal, cal_vol, query, query_vol)
    c = cal[[*CROP, "h"]].assign(vol_bin=cb)
    q = query[[*CROP, "h"]].assign(vol_bin=qb)
    errors = np.log(cal["y"].to_numpy() / cal_point.to_numpy())
    return bands(c, pd.Series(errors, index=c.index), q, query_point, levels=MONDRIAN[scheme])
