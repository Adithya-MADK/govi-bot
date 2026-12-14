import pandas as pd

from govi.forecast.data import clean, market_calendar, merge_series


def _rows(rows):
    df = pd.DataFrame(rows, columns=["date", "market", "commodity", "variety", "lo", "hi"])
    df["date"] = pd.to_datetime(df["date"])
    df["mid"] = (df["lo"] + df["hi"]) / 2
    return df


def test_clean_merges_pettah_into_peliyagoda_and_other_into_unlabelled():
    df = _rows([
        ("2021-01-04", "Pettah", "Carrot", "", 100, 110),
        ("2021-01-05", "Peliyagoda", "Carrot", "", 120, 130),
        ("2021-01-04", "Dambulla", "Brinjal", "Other", 80, 90),
        ("2023-01-05", "Dambulla", "Brinjal", "", 85, 95),
        ("2021-01-04", "Dambulla", "Brinjal", "Village", 60, 70),
    ])
    out, stats = clean(df)
    carrot = out[out["commodity"] == "Carrot"]
    assert set(carrot["market"]) == {"Peliyagoda"} and len(carrot) == 2
    assert sorted(out[out["commodity"] == "Brinjal"]["variety"]) == ["", "", "Village"]
    assert stats["rows_out"] == 5


def test_merge_keeps_the_new_name_when_both_exist_on_a_date():
    df = _rows([("2021-06-01", "Pettah", "Beans", "", 100, 100),
                ("2021-06-01", "Peliyagoda", "Beans", "", 200, 200)])
    out = merge_series(df, {("Beans", "", "Pettah"): ("Beans", "", "Peliyagoda")})
    assert len(out) == 1 and out["mid"].iloc[0] == 200


def test_clean_drops_ranges_with_max_over_three_times_min():
    df = _rows([("2018-10-11", "Dambulla", "Brinjal", "", 60, 6060),
                ("2018-10-12", "Dambulla", "Brinjal", "", 60, 180)])
    out, stats = clean(df)
    assert stats["dropped_wide_range"] == 1
    assert out["hi"].tolist() == [180]


def test_market_calendar_counts_trading_days_per_market():
    df = _rows([
        ("2024-01-01", "Dambulla", "Carrot", "", 1, 1),
        ("2024-01-01", "Dambulla", "Beans", "", 1, 1),   # same day, counted once
        ("2024-01-03", "Dambulla", "Beans", "", 1, 1),
        ("2024-01-02", "Meegoda", "Beans", "", 1, 1),
    ])
    cal = market_calendar(df)
    dam = cal[cal["market"] == "Dambulla"]
    assert dam["day_index"].tolist() == [0, 1]
    assert dam["date"].dt.day.tolist() == [1, 3]
    assert cal[cal["market"] == "Meegoda"]["day_index"].tolist() == [0]
