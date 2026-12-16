"""Forecast examples: one row per (series, issue date, horizon), built without looking ahead.

Vocabulary used across the forecast package:

- **issue date T**: the day the bot answers. In the backtest, every trading day of the market.
- **lag**: a bulletin for price date D is only available on D + lag days (default 1).
- **cutoff = T - lag**: the newest price date that is known on T. Everything a forecast uses
  must be dated on or before the cutoff.
- **target date**: the h-th trading day of the market *after* T (h = 1 or 7). Its price is what we
  forecast; with lag 1 the bot is really forecasting h + 1 trading days past its newest data.
- **p0**: the latest known price of the series (dated <= cutoff), the anchor of every forecast.
"""

from __future__ import annotations

import pandas as pd

from govi.forecast.data import SERIES, market_calendar

DEFAULT_LAG_DAYS = 1
HORIZONS = (1, 7)
# Calendar days allowed between the issue date and the target date. Longer means the market
# calendar jumped across an outage, so the row is not a real 1- or 7-day forecast.
MAX_TARGET_GAP = {1: 5, 7: 14}
# p0 older than this (days before the cutoff) is too stale to anchor a forecast.
MAX_AGE_DAYS = 14


def asof(left: pd.DataFrame, right: pd.DataFrame, on_left: str, on_right: str, by: list[str],
         tolerance_days: int) -> pd.DataFrame:
    """For each left row, the latest right row with right[on_right] <= left[on_left], same `by`."""
    left = left.assign(**{on_left: left[on_left].astype("datetime64[ns]")})
    right = right.assign(**{on_right: right[on_right].astype("datetime64[ns]")})
    left = left.sort_values(on_left, kind="stable")
    right = right.sort_values(on_right, kind="stable")
    return pd.merge_asof(left, right, left_on=on_left, right_on=on_right, by=by,
                         direction="backward", tolerance=pd.Timedelta(days=tolerance_days))


def build_examples(panel: pd.DataFrame, series: pd.DataFrame | None = None,
                   horizons: tuple[int, ...] = HORIZONS, lag_days: int = DEFAULT_LAG_DAYS,
                   start: pd.Timestamp | None = None, end: pd.Timestamp | None = None,
                   labelled_only: bool = True) -> pd.DataFrame:
    """Rows of (series, issue_date, cutoff, h, target_date, info_date, p0, y).

    panel: the cleaned panel (all series; it defines the market calendars).
    series: which series to build rows for (default: all).
    start/end: limit issue dates (inclusive).
    labelled_only: drop rows whose target day has no price for the crop (cannot be scored).
    """
    cal = market_calendar(panel)
    obs = panel[[*SERIES, "date", "mid"]]
    if series is not None:
        obs = obs.merge(series[SERIES].drop_duplicates(), on=SERIES)

    first = obs.groupby(SERIES)["date"].min().rename("first_obs").reset_index()
    iss = first.merge(cal, on="market")
    iss = iss[iss["date"] > iss["first_obs"]].drop(columns="first_obs")
    iss = iss.rename(columns={"date": "issue_date"})
    if start is not None:
        iss = iss[iss["issue_date"] >= start]
    if end is not None:
        iss = iss[iss["issue_date"] <= end]
    iss["cutoff"] = iss["issue_date"] - pd.Timedelta(days=lag_days)

    known = obs.rename(columns={"date": "info_date", "mid": "p0"})
    base = asof(iss, known, "cutoff", "info_date", SERIES, MAX_AGE_DAYS).dropna(subset=["p0"])

    targets = cal.rename(columns={"date": "target_date", "day_index": "target_index"})
    prices = obs.rename(columns={"date": "target_date", "mid": "y"})
    out = []
    for h in horizons:
        t = base.assign(h=h, target_index=base["day_index"] + h)
        t = t.merge(targets, on=["market", "target_index"])
        t = t[(t["target_date"] - t["issue_date"]).dt.days <= MAX_TARGET_GAP[h]]
        t = t.merge(prices, on=[*SERIES, "target_date"], how="left")
        out.append(t.drop(columns=["day_index", "target_index"]))
    ex = pd.concat(out, ignore_index=True)
    if labelled_only:
        ex = ex.dropna(subset=["y"])
    cols = [*SERIES, "issue_date", "cutoff", "h", "target_date", "info_date", "p0", "y"]
    return ex[cols].sort_values([*SERIES, "h", "issue_date"]).reset_index(drop=True)
