"""Sri Lankan calendar features: public holidays, Poya days and festival seasons.

Holidays are announced in advance, so features may describe the *target* date (unlike prices,
which must be known by the cutoff). Source: the `holidays` package, country LK, which lists
every Poya day for 2003-2027.
"""

from __future__ import annotations

from functools import cache

import holidays
import numpy as np
import pandas as pd

FIRST_YEAR, LAST_YEAR = 2014, 2027
CLIP = 45  # days; "far from the festival" beyond this


@cache
def holiday_table() -> pd.DataFrame:
    """date, name, is_poya for every LK public holiday in FIRST_YEAR..LAST_YEAR."""
    h = holidays.country_holidays("LK", years=range(FIRST_YEAR, LAST_YEAR + 1), language="en_US")
    df = pd.DataFrame(sorted(h.items()), columns=["date", "name"])
    df["date"] = pd.to_datetime(df["date"]).astype("datetime64[ns]")
    df["is_poya"] = df["name"].str.contains("Poya")
    return df


def _signed_days_to(dates: pd.Series, month: int, day: int) -> np.ndarray:
    """Days from each date to the nearest (this, last or next year's) month/day; negative = past."""
    out = np.full(len(dates), np.inf)
    years = dates.dt.year.to_numpy()
    for dy in (-1, 0, 1):
        anchor = pd.to_datetime(pd.DataFrame({"year": years + dy, "month": month, "day": day}))
        diff = (anchor.to_numpy() - dates.to_numpy()).astype("timedelta64[D]").astype(float)
        out = np.where(np.abs(diff) < np.abs(out), diff, out)
    return np.clip(out, -CLIP, CLIP)


def calendar_features(target: pd.Series, cutoff: pd.Series) -> pd.DataFrame:
    """Features of the target date, and of the days between the cutoff and the target."""
    target = target.astype("datetime64[ns]").reset_index(drop=True)
    cutoff = cutoff.astype("datetime64[ns]").reset_index(drop=True)
    hol = holiday_table()
    hdays = hol["date"].drop_duplicates().sort_values().to_numpy()
    poya = hol.loc[hol["is_poya"], "date"].to_numpy()
    doy = target.dt.day_of_year
    t = target.to_numpy()
    nxt = np.searchsorted(hdays, t, side="left")          # first holiday >= target
    prv = np.searchsorted(hdays, t, side="right") - 1     # last holiday <= target
    big = np.datetime64("2100-01-01")
    nxt_d = np.where(nxt < len(hdays), hdays[np.minimum(nxt, len(hdays) - 1)], big)
    prv_d = np.where(prv >= 0, hdays[np.maximum(prv, 0)], np.datetime64("1900-01-01"))
    days = np.timedelta64(1, "D")
    # holidays strictly after the cutoff and up to the target (markets may close or spike)
    n_between = np.searchsorted(hdays, t, side="right") - \
        np.searchsorted(hdays, cutoff.to_numpy(), side="right")
    return pd.DataFrame({
        "cal_dow": target.dt.day_of_week,
        "cal_month": target.dt.month,
        "cal_doy_sin": np.sin(2 * np.pi * doy / 365.25),
        "cal_doy_cos": np.cos(2 * np.pi * doy / 365.25),
        "cal_is_holiday": np.isin(t, hdays).astype(int),
        "cal_is_poya": np.isin(t, poya).astype(int),
        "cal_days_to_holiday": np.clip((nxt_d - t) / days, 0, 30),
        "cal_days_since_holiday": np.clip((t - prv_d) / days, 0, 30),
        "cal_holidays_ahead": n_between,
        "cal_days_to_avurudu": _signed_days_to(target, 4, 14),
        "cal_days_to_christmas": _signed_days_to(target, 12, 25),
    })
