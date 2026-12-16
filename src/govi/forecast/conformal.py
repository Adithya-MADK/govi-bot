"""Mondrian split-conformal ranges for the model, calibrated on its own track record.

Split conformal: take the model's errors on forecasts it was not trained on and use their
percentiles as the range. Here those are the model's own past forecasts: every week, the errors
of the forecasts made in the last CAL_DAYS whose actual price has been published by then. The live
bot can do exactly the same, and the ranges keep up when markets become more or less volatile.

One pool of errors gives the stated coverage only *on average*: volatile crops (Green Chilli,
Tomato) would be under-covered and calm ones (potatoes) over-covered. Mondrian conformal does the
same thing separately inside groups ("Mondrian" after the painter's blocks): here, per crop x
horizon x volatility level. The volatility level is low/mid/high from the series' last-28-day
volatility, cut at that crop's own terciles in the calibration errors. So each crop gets its own
range, narrower in a calm month and wider in a wild one. A group with fewer than MIN_N
calibration errors uses the next, coarser group.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from govi.forecast.intervals import LEVELS, bands

CAL_DAYS = 365
BLOCK_DAYS = 7
# Adaptive conformal inference: weekly step size, and the most the level may move from nominal
ACI_GAMMA = 0.2
ACI_MAX_SHIFT = 8.0  # percentage points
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
                   scheme: str = "crop_vol", coverages=LEVELS) -> pd.DataFrame:
    """lo{c}/hi{c} ranges for query rows from calibration errors log(y / cal_point)."""
    cb, qb = vol_bins(cal, cal_vol, query, query_vol)
    c = cal[[*CROP, "h"]].assign(vol_bin=cb)
    q = query[[*CROP, "h"]].assign(vol_bin=qb)
    errors = np.log(cal["y"].to_numpy() / cal_point.to_numpy())
    return bands(c, pd.Series(errors, index=c.index), q, query_point, levels=MONDRIAN[scheme],
                 coverages=coverages)


def track_record_bands(track: pd.DataFrame, query_mask: np.ndarray, lag_days: int,
                       scheme: str = "crop_vol", cal_days: int = CAL_DAYS,
                       block_days: int = BLOCK_DAYS, adaptive: bool = True) -> pd.DataFrame:
    """Ranges for the query rows of `track` (columns commodity, variety, h, issue_date,
    target_date, y, point, vol), recomputed every block_days.

    For rows issued in [B, B + block_days), the calibration errors are those of track rows with
    an actual published by then (target_date <= B - lag) and issued in the CAL_DAYS before B.

    adaptive (ACI, Gibbs & Candes 2021): per horizon and range level, the level used is nudged
    each week by ACI_GAMMA x (target miss rate - miss rate of the ranges issued earlier whose
    actual was published since the last update). Too many misses -> wider ranges next week.
    """
    return _track_record(track, query_mask, lag_days, scheme, cal_days, block_days, adaptive)[0]


def aci_state(track: pd.DataFrame, query_mask: np.ndarray, lag_days: int, until: pd.Timestamp,
              scheme: str = "crop_vol", cal_days: int = CAL_DAYS,
              block_days: int = BLOCK_DAYS) -> dict[tuple[int, int], float]:
    """The adaptive level shifts {(h, level): percentage points} after replaying the ranges of
    the query rows week by week and scoring every one whose actual was published by `until`.
    The live bot starts from these."""
    return _track_record(track, query_mask, lag_days, scheme, cal_days, block_days, True,
                         final_cut=until)[1]


def effective_levels(shift: dict[tuple[int, int], float], h: int) -> dict[int, float]:
    return {c: min(99.5, max(1.0, c + shift.get((h, c), 0.0))) for c in LEVELS}


def _track_record(track, query_mask, lag_days, scheme, cal_days, block_days, adaptive,
                  final_cut: pd.Timestamp | None = None):
    q = track[query_mask]
    start = q["issue_date"].min()
    block = ((q["issue_date"] - start).dt.days // block_days).to_numpy()
    shift = {(h, c): 0.0 for h in q["h"].unique() for c in LEVELS}
    issued: list[pd.DataFrame] = []
    prev_cut = None

    def update(cut):
        if not (adaptive and issued and prev_cut is not None):
            return
        done = pd.concat(issued)
        new = done[(done["target_date"] > prev_cut) & (done["target_date"] <= cut)]
        for (h, c), s in shift.items():
            r = new[new["h"] == h]
            if len(r):
                miss = 100 * ((r["y"] < r[f"lo{c}"]) | (r["y"] > r[f"hi{c}"])).mean()
                s += ACI_GAMMA * (miss - (100 - c))
                shift[(h, c)] = float(np.clip(s, -ACI_MAX_SHIFT, ACI_MAX_SHIFT))

    out = []
    for k in np.unique(block):
        b0 = start + pd.Timedelta(days=int(k) * block_days)
        cut = b0 - pd.Timedelta(days=lag_days)
        update(cut)
        prev_cut = cut
        qk = q[block == k]
        hist = track[(track["target_date"] <= cut)
                     & (track["issue_date"] >= b0 - pd.Timedelta(days=cal_days))]
        for h, qh in qk.groupby("h"):
            b = mondrian_bands(hist, hist["point"], hist["vol"], qh, qh["point"], qh["vol"],
                               scheme, coverages=effective_levels(shift, h))
            out.append(b)
            if adaptive:
                issued.append(qh[["h", "target_date", "y"]].join(b))
    if final_cut is not None:
        update(final_cut)
    return pd.concat(out).loc[q.index], shift
