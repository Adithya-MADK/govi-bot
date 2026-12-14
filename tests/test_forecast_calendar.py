import pandas as pd

from govi.forecast.calendar import LAST_YEAR, calendar_features, holiday_table


def test_poya_days_are_listed_for_every_year_we_forecast():
    hol = holiday_table()
    per_year = hol[hol["is_poya"]].groupby(hol["date"].dt.year).size()
    for y in range(2015, LAST_YEAR + 1):
        assert 12 <= per_year.get(y, 0) <= 14, y   # 12-13 full moons, rarely an extra Poya


def test_known_dates():
    hol = holiday_table().set_index("date")["name"]
    assert "Vesak" in hol[pd.Timestamp("2025-05-12")]
    assert "New Year" in hol[pd.Timestamp("2025-04-14")]
    assert "Poya" in hol[pd.Timestamp("2025-12-04")]        # Unduvap
    assert pd.Timestamp("2026-12-25") in hol.index


def test_calendar_features_for_a_target_date():
    t = pd.Series(pd.to_datetime(["2025-04-12", "2025-04-20", "2025-12-25"]))
    c = pd.Series(pd.to_datetime(["2025-04-10", "2025-04-10", "2025-12-23"]))
    f = calendar_features(t, c)
    assert f["cal_is_poya"].tolist() == [1, 0, 0]          # 2025-04-12 is Bak Poya
    assert f["cal_days_to_avurudu"].tolist() == [2, -6, 45]  # clipped far from April
    assert f["cal_days_to_christmas"].iloc[2] == 0
    assert f["cal_holidays_ahead"].iloc[1] == 4            # Bak Poya, Apr 13, Apr 14, Apr 18
    assert f["cal_dow"].iloc[0] == 5                       # Saturday
