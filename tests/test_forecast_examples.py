"""The forecast examples and baselines must only use prices published by the issue date."""

import pandas as pd
import pytest

from govi.forecast.baselines import point_forecasts
from govi.forecast.examples import build_examples
from tests.forecast_helpers import make_panel, random_panel

D = pd.Timestamp("2024-01-01")


def day(n):
    return D + pd.Timedelta(days=n)


def test_lag_one_uses_yesterdays_price_and_targets_the_next_trading_day():
    ex = build_examples(make_panel(range(10)), horizons=(1,), lag_days=1)
    row = ex[ex["issue_date"] == day(5)].iloc[0]
    assert row["cutoff"] == day(4) and row["info_date"] == day(4)
    assert row["p0"] == 104           # price of day 4, not day 5
    assert row["target_date"] == day(6) and row["y"] == 106


def test_lag_zero_uses_the_issue_days_price():
    ex = build_examples(make_panel(range(10)), horizons=(1,), lag_days=0)
    row = ex[ex["issue_date"] == day(5)].iloc[0]
    assert row["p0"] == 105


def test_horizon_counts_market_trading_days_not_calendar_days():
    # the market is closed on days 3 and 4 (no crop at all), so the 7th trading day after
    # day 1 is day 10 (2, 5, 6, 7, 8, 9, 10)
    ex = build_examples(make_panel([0, 1, 2, 5, 6, 7, 8, 9, 10]), horizons=(1, 7), lag_days=0)
    assert ex[(ex["issue_date"] == day(2)) & (ex["h"] == 1)]["target_date"].iloc[0] == day(5)
    assert ex[(ex["issue_date"] == day(1)) & (ex["h"] == 7)]["target_date"].iloc[0] == day(10)


def test_missing_crop_on_target_day_is_not_scored_and_not_imputed():
    panel = pd.concat([make_panel(range(6), crops=("Beans",)),
                       make_panel([0, 1, 2, 4, 5], crops=("Carrot",))])
    ex = build_examples(panel, horizons=(1,), lag_days=0)
    carrot = ex[ex["commodity"] == "Carrot"]
    assert day(3) not in set(carrot["target_date"])    # Beans traded, Carrot had no price
    unl = build_examples(panel, horizons=(1,), lag_days=0, labelled_only=False)
    row = unl[(unl["commodity"] == "Carrot") & (unl["target_date"] == day(3))]
    assert len(row) == 1 and row["y"].isna().all()


def test_targets_across_a_long_outage_are_dropped():
    ex = build_examples(make_panel([0, 1, 2, 30, 31]), horizons=(1,), lag_days=0)
    assert day(30) not in set(ex["target_date"])       # 28 days after day 2: not a 1-day forecast
    assert day(31) in set(ex["target_date"])


def test_stale_last_price_is_not_used():
    # Carrot unseen for 20 days while the market keeps trading Beans
    panel = pd.concat([make_panel(range(40), crops=("Beans",)),
                       make_panel(list(range(5)) + list(range(25, 40)), crops=("Carrot",))])
    ex = build_examples(panel, horizons=(1,), lag_days=1)
    carrot = ex[ex["commodity"] == "Carrot"]
    assert not ((carrot["issue_date"] > day(20)) & (carrot["issue_date"] <= day(25))).any()


def test_seasonal_naive_uses_the_targets_weekday_from_published_prices():
    panel = make_panel(range(30))
    ex = build_examples(panel, horizons=(1,), lag_days=1)
    pts = point_forecasts(ex, panel)
    i = ex.index[ex["issue_date"] == day(20)][0]
    assert ex.loc[i, "target_date"] == day(21)
    assert pts.loc[i, "seasonal_naive"] == 100 + 14   # day 14: latest same weekday <= day 19
    assert pts.loc[i, "rolling_mean_7"] == pytest.approx(100 + 16)  # mean of days 13..19
    assert pts.loc[i, "naive"] == 100 + 19


@pytest.mark.parametrize("lag", [0, 1, 2])
def test_no_lookahead_changing_unpublished_prices_changes_nothing(lag):
    """For every issue date T, rewriting all prices dated after T - lag must leave the
    forecast inputs at T unchanged."""
    panel = random_panel(n_days=120)
    ex = build_examples(panel, lag_days=lag)
    pts = point_forecasts(ex, panel)
    for t in sorted(ex["issue_date"].unique())[20::15]:
        cutoff = pd.Timestamp(t) - pd.Timedelta(days=lag)
        future = panel["date"] > cutoff
        changed = panel.assign(mid=panel["mid"].where(~future, panel["mid"] * 7))
        ex2 = build_examples(changed, lag_days=lag)
        pts2 = point_forecasts(ex2, changed)
        cols = ["commodity", "market", "h"]
        a = ex[ex["issue_date"] == t].join(pts).sort_values(cols).reset_index(drop=True)
        b = ex2[ex2["issue_date"] == t].join(pts2).sort_values(cols).reset_index(drop=True)
        inputs = ["info_date", "p0", "naive", "seasonal_naive", "rolling_mean_7", "target_date"]
        pd.testing.assert_frame_equal(a[cols + inputs], b[cols + inputs])
        assert (b["y"] != a["y"]).all()                   # only the labels moved
