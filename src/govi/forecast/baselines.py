"""Point baselines. Each returns a forecast price per example row, using only prices <= cutoff.

- naive: the last known price (p0).
- seasonal_naive: the latest known price on the same weekday as the target day (at most two
  weeks old), i.e. "same weekday last week"; falls back to p0 when there is none.
- rolling_mean_7: the mean of the last 7 known prices of the series.
"""

from __future__ import annotations

import pandas as pd

from govi.forecast.data import SERIES
from govi.forecast.examples import MAX_AGE_DAYS, asof

POINT_BASELINES = ("naive", "seasonal_naive", "rolling_mean_7")


def naive(ex: pd.DataFrame, panel: pd.DataFrame) -> pd.Series:
    return ex["p0"].copy()


def seasonal_naive(ex: pd.DataFrame, panel: pd.DataFrame) -> pd.Series:
    obs = panel[[*SERIES, "date", "mid"]].copy()
    obs["wd"] = obs["date"].dt.day_of_week
    left = ex[[*SERIES, "cutoff", "target_date"]].copy()
    left["wd"] = left["target_date"].dt.day_of_week
    left["_row"] = range(len(left))
    m = asof(left, obs.rename(columns={"date": "sn_date", "mid": "sn"}), "cutoff", "sn_date",
             [*SERIES, "wd"], 14).sort_values("_row")
    out = pd.Series(m["sn"].to_numpy(), index=ex.index)
    return out.fillna(ex["p0"])


def rolling_mean(ex: pd.DataFrame, panel: pd.DataFrame, n: int = 7) -> pd.Series:
    obs = panel[[*SERIES, "date", "mid"]].sort_values([*SERIES, "date"]).copy()
    obs["rm"] = obs.groupby(SERIES)["mid"].transform(lambda x: x.rolling(n, min_periods=1).mean())
    left = ex[[*SERIES, "cutoff"]].copy()
    left["_row"] = range(len(left))
    m = asof(left, obs.rename(columns={"date": "rm_date"})[[*SERIES, "rm_date", "rm"]],
             "cutoff", "rm_date", SERIES, MAX_AGE_DAYS).sort_values("_row")
    return pd.Series(m["rm"].to_numpy(), index=ex.index).fillna(ex["p0"])


def point_forecasts(ex: pd.DataFrame, panel: pd.DataFrame) -> pd.DataFrame:
    """One column per point baseline, aligned with ex."""
    return pd.DataFrame({"naive": naive(ex, panel), "seasonal_naive": seasonal_naive(ex, panel),
                         "rolling_mean_7": rolling_mean(ex, panel)}, index=ex.index)
