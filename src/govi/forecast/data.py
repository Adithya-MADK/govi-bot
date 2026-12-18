"""Load HARTI daily wholesale prices into a tidy panel for forecasting.

One row per (date, market, commodity, variety) with the published min and max and their mid point.
A *series* is one (commodity, variety, market) combination; it is what we forecast.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

SERIES = ["commodity", "variety", "market"]

_SQL = """
select r.period_start as date, m.name as market, c.canonical_name as commodity, r.variety,
       r.min_price::float as lo, r.max_price::float as hi
from range_prices r
join markets m on m.id = r.market_id
join commodities c on c.id = r.commodity_id
where r.source = 'harti_daily' and r.price_type = 'wholesale'
  and r.period_start >= :since
"""
EARLIEST = dt.date(1900, 1, 1)


def load_raw(s: Session, since: dt.date | None = None) -> pd.DataFrame:
    """HARTI daily wholesale rows (all of them, or from `since`), exactly as stored."""
    df = pd.DataFrame(s.execute(text(_SQL), {"since": since or EARLIEST}).all(),
                      columns=["date", "market", "commodity", "variety", "lo", "hi"])
    df["date"] = pd.to_datetime(df["date"])
    df["mid"] = (df["lo"] + df["hi"]) / 2
    return df.sort_values(["date", *SERIES]).reset_index(drop=True)


def merge_series(df: pd.DataFrame, rename: dict[tuple[str, str, str], tuple[str, str, str]]
                 ) -> pd.DataFrame:
    """Rename series keys (commodity, variety, market) so that one series continues another.

    When the old and new name both have a price on the same date, the new name's row wins.
    Used where the source relabelled the same thing, e.g. the Colombo market moving from
    Pettah to Peliyagoda.
    """
    if not rename:
        return df
    df = df.copy()
    keys = list(zip(df["commodity"], df["variety"], df["market"], strict=True))
    renamed = [rename.get(k) for k in keys]
    is_old = pd.Series([r is not None for r in renamed], index=df.index)
    for col, i in (("commodity", 0), ("variety", 1), ("market", 2)):
        df.loc[is_old, col] = [r[i] for r in renamed if r is not None]
    # keep the row that was not renamed when both exist for the same key and date
    df["_old"] = is_old
    df = df.sort_values("_old").drop_duplicates(["date", *SERIES], keep="first")
    return df.drop(columns="_old").sort_values(["date", *SERIES]).reset_index(drop=True)


# Same series under two names (checked in docs/data_review.md):
# - Pettah and Peliyagoda never report on the same date; HARTI's Colombo column changed name in
#   2021 and both sit ~10.5% above Dambulla, so they are one series, kept under the current name.
# - Brinjal and Bitter Gourd "Other" (to 2023-01) and unlabelled (from 2022-02) never share a
#   date and market: the 2022-23 Min/Max layout dropped the word "Other".
MARKET_RENAME = {"Pettah": "Peliyagoda"}
VARIETY_RENAME = {("Brinjal", "Other"): "", ("Bitter Gourd", "Other"): ""}
# A max more than 3x the min is almost always a typo (60-6060, 45-450). This uses the row alone,
# so the same rule can be applied on the day of a prediction.
MAX_RANGE_RATIO = 3.0

# Final, untouched test period. Everything before it is for building and tuning.
TEST_START = pd.Timestamp("2025-01-01")
# A series is modelled if it has enough history to learn from and enough test days to judge it.
MIN_TRAIN_OBS, MIN_TEST_OBS = 500, 150


def clean(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Apply the series merges and drop implausible rows. Returns (panel, counts of changes)."""
    stats = {"rows_in": len(df)}
    bad = df["hi"] > MAX_RANGE_RATIO * df["lo"]
    stats["dropped_wide_range"] = int(bad.sum())
    df = df[~bad]
    rename = {}
    for c, v, m in df[SERIES].drop_duplicates().itertuples(index=False):
        new = (c, VARIETY_RENAME.get((c, v), v), MARKET_RENAME.get(m, m))
        if new != (c, v, m):
            rename[(c, v, m)] = new
    out = merge_series(df, rename)
    stats["dropped_duplicate_after_merge"] = len(df) - len(out)
    stats["rows_out"] = len(out)
    return out, stats


def modelable_series(panel: pd.DataFrame) -> pd.DataFrame:
    """The (commodity, variety, market) series that pass the data-review rule."""
    before = panel[panel["date"] < TEST_START].groupby(SERIES).size()
    after = panel[panel["date"] >= TEST_START].groupby(SERIES).size()
    n = pd.concat({"before": before, "after": after}, axis=1).fillna(0)
    ok = n[(n["before"] >= MIN_TRAIN_OBS) & (n["after"] >= MIN_TEST_OBS)]
    return ok.reset_index()[SERIES]


def load_panel(s: Session, since: dt.date | None = None) -> pd.DataFrame:
    return clean(load_raw(s, since))[0]


def market_calendar(df: pd.DataFrame) -> pd.DataFrame:
    """Trading days per market: the dates on which that market reported any crop.

    Returns columns market, date, day_index (0, 1, 2, ... in date order within the market),
    so "h market days ahead" is simply day_index + h.
    """
    cal = df[["market", "date"]].drop_duplicates().sort_values(["market", "date"])
    cal["day_index"] = cal.groupby("market").cumcount()
    return cal.reset_index(drop=True)


def load_weather(s: Session, since: dt.date | None = None) -> pd.DataFrame:
    """Observed daily weather (forecast rows excluded), one row per location and date."""
    rows = s.execute(text("select location, date, rain_mm, temp_mean_c from weather_daily "
                          "where not is_forecast and date >= :since"),
                     {"since": since or EARLIEST}).all()
    df = pd.DataFrame(rows, columns=["location", "date", "rain_mm", "temp_mean_c"])
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values(["location", "date"]).reset_index(drop=True)
