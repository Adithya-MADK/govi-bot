"""Per-crop policy, live training and prediction: same rules as the backtest, no look-ahead."""

import numpy as np
import pandas as pd
import pytest

from govi.forecast import live
from govi.forecast import model as gbm
from govi.forecast.policy import (
    LOW_CONFIDENCE,
    MODEL_CONFIDENCE,
    NOT_MODELLED,
    apply_policy,
    choose_policy,
    verdict_changes,
)
from govi.forecast.store import to_rows
from tests.forecast_helpers import make_panel, random_panel, random_weather


def skill_rows():
    return pd.DataFrame({
        "commodity": ["Carrot", "Carrot", "Beans", "Beans"], "variety": ["", "", "", ""],
        "h": [1, 7, 1, 7], "skill": [0.1, 0.2, 0.01, 0.1], "skill_lo": [0.05, 0.1, -0.02, 0.02],
        "skill_hi": [0.2, 0.3, 0.04, 0.2],
        "verdict": ["clear gain", "clear gain", "no reliable gain", "small gain"],
        "interval_score_pct90_model": [50, 90, 40, 110], "interval_score_pct90_spread": [60, 100,
                                                                                         45, 100]})


def test_policy_falls_back_where_dev_shows_no_gain():
    p = choose_policy(skill_rows()).set_index(["commodity", "h"])
    assert tuple(p.loc[("Carrot", 1), ["point", "range", "confidence"]]) == \
        ("model", "model", MODEL_CONFIDENCE)
    assert tuple(p.loc[("Beans", 1), ["point", "range", "confidence"]]) == \
        ("naive", "naive_conformal", LOW_CONFIDENCE)
    # a gain on the point but a worse interval score: model point, history-spread range
    assert tuple(p.loc[("Beans", 7), ["point", "range"]]) == ("model", "naive_conformal")


def test_apply_policy_takes_each_part_from_the_chosen_method():
    key = dict(commodity=["Carrot", "Beans"], variety=["", ""], market=["Dambulla"] * 2,
               issue_date=pd.to_datetime(["2025-01-02"] * 2), h=[1, 1],
               target_date=pd.to_datetime(["2025-01-03"] * 2), p0=[100.0, 50.0],
               y=[110.0, 55.0], fold=pd.to_datetime(["2025-01-01"] * 2))
    bands = lambda k: {f"{s}{c}": [k * (1 + (c / 100 if s == "hi" else -c / 100))] * 2  # noqa: E731
                       for c in (50, 80, 90) for s in ("lo", "hi")}
    preds = pd.concat([
        pd.DataFrame({**key, "point": [105.0, 52.0], **bands(1), "method": "lgbm"}),
        pd.DataFrame({**key, "point": [100.0, 50.0], **bands(2), "method": "naive"}),
        pd.DataFrame({**key, "point": [100.0, 50.0], **bands(3), "method": "naive_conformal"}),
    ], ignore_index=True)
    g = apply_policy(preds, choose_policy(skill_rows())).set_index("commodity")
    assert g.loc["Carrot", "point"] == 105.0 and g.loc["Carrot", "lo90"] == pytest.approx(0.1)
    assert g.loc["Beans", "point"] == 50.0 and g.loc["Beans", "lo90"] == pytest.approx(0.3)
    assert g.loc["Beans", "confidence"] == LOW_CONFIDENCE


def test_verdict_changes_flags_flips():
    dev = skill_rows()
    test = dev.assign(verdict=["clear gain", "small gain", "small gain", "small gain"])
    v = verdict_changes(dev, test).set_index(["commodity", "h"])
    assert v.loc[("Beans", 1), "flips"] and not v.loc[("Carrot", 7), "flips"]
    assert v.loc[("Carrot", 7), "any_change"]


def test_next_trading_days_uses_data_then_projects_open_weekdays():
    # trades Monday-Friday only, through 2024-12-31 (a Tuesday)
    days = [d for d in range(0, 366) if (pd.Timestamp("2024-01-01") + pd.Timedelta(days=d))
            .day_of_week < 5]
    panel = make_panel(days)
    out = live.next_trading_days(panel, "Dambulla", pd.Timestamp("2024-12-27"), 3)
    assert [d.strftime("%a %m-%d") for d in out] == ["Mon 12-30", "Tue 12-31", "Wed 01-01"]
    out = live.next_trading_days(panel, "Dambulla", pd.Timestamp("2025-01-03"), 2)
    assert all(d.day_of_week < 5 for d in out) and out[0] > pd.Timestamp("2025-01-03")


def test_series_for_matches_varieties_and_renamed_market():
    panel = pd.concat([make_panel([0, 1], crops=("Potato (Local)", "Potato (Imported)"),
                                  market="Peliyagoda"),
                       make_panel([0, 1], crops=("Carrot",), market="Dambulla")])
    s = live.series_for(panel, "potato", "Pettah")
    assert sorted(s["commodity"]) == ["Potato (Imported)", "Potato (Local)"]
    assert set(s["market"]) == {"Peliyagoda"}
    with pytest.raises(ValueError):
        live.series_for(panel, "Mango", "Dambulla")


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setitem(gbm.CHOSEN, "rounds", 30)
    mp.setitem(gbm.CHOSEN, "params", {"min_data_in_leaf": 20, "num_threads": 1,
                                      "deterministic": True})
    mp.setattr(live, "modelable_series",
               lambda p: p[["commodity", "variety", "market"]].drop_duplicates())
    panel, weather = random_panel(n_days=900), random_weather(n_days=900)
    policy = choose_policy(skill_rows())
    until = pd.Timestamp("2024-03-31")
    d = live.train(panel, weather, policy, 1, until, out_dir=tmp_path_factory.mktemp("m"),
                   log=lambda *_: None)
    yield panel, weather, live.load(models_dir=d.parent), until
    mp.undo()


def test_train_saves_a_loadable_model(trained):
    *_, saved, until = trained
    assert saved.manifest["until"] == "2024-03-31"
    assert saved.track["target_date"].max() <= until
    assert {(r["h"], r["level"]) for r in saved.manifest["aci_shift"]} == \
        {(h, c) for h in (1, 7) for c in (50, 80, 90)}


def test_forecast_ignores_everything_after_the_cutoff(trained):
    panel, weather, saved, until = trained
    issue = until + pd.Timedelta(days=1)
    series = live.series_for(panel, "Carrot", "Dambulla")
    a = live.forecast(saved, panel, weather, issue, series)
    later = panel["date"] > issue - pd.Timedelta(days=1)
    scrambled = panel.assign(mid=panel["mid"].where(~later, panel["mid"] * 3))
    wet = weather.assign(rain_mm=weather["rain_mm"].where(weather["date"] < issue, 500.0))
    b = live.forecast(saved, scrambled, wet, issue, series)
    cols = ["point", "model_point", "lo50", "hi50", "lo80", "hi80", "lo90", "hi90"]
    pd.testing.assert_frame_equal(a[cols], b[cols])
    assert len(a) == 2 and set(a["h"]) == {1, 7}
    assert (a["lo50"] <= a["hi50"]).all() and (a["lo90"] <= a["lo50"]).all() \
        and (a["hi50"] <= a["hi90"]).all()
    assert a["y"].notna().any()          # the actual is attached when already known


def test_forecast_needs_only_the_last_year_of_history(trained):
    """The bot loads the last HISTORY_DAYS (800) only; even 400 days give identical forecasts."""
    from govi.bot.service import HISTORY_DAYS
    panel, weather, saved, until = trained
    issue = until + pd.Timedelta(days=1)
    series = saved.series[["commodity", "variety", "market"]]
    full = live.forecast(saved, panel, weather, issue, series)
    since = issue - pd.Timedelta(days=400)
    short = live.forecast(saved, panel[panel["date"] >= since], weather[weather["date"] >= since],
                          issue, series)
    cols = ["point", "model_point", "p0", "target_date",
            *[c for c in full if c[:2] in ("lo", "hi")]]
    assert HISTORY_DAYS >= 400 and len(full) == len(short) > 0
    pd.testing.assert_frame_equal(full[cols], short[cols])


def test_forecast_uses_the_policy(trained):
    panel, weather, saved, until = trained
    issue = until + pd.Timedelta(days=1)
    f = live.forecast(saved, panel, weather, issue, live.series_for(panel, "Beans", "Meegoda"))
    r1 = f[f["h"] == 1].iloc[0]
    assert r1["point"] == r1["p0"] and r1["confidence"] == LOW_CONFIDENCE
    assert r1["range_source"] == "naive_conformal"
    r7 = f[f["h"] == 7].iloc[0]
    assert r7["point"] == r7["model_point"] and r7["range_source"] == "naive_conformal"


def test_series_not_in_the_model_fall_back(trained):
    panel, weather, saved, until = trained
    saved2 = live.Saved(saved.dir, saved.manifest, saved.model, saved.track, saved.policy,
                        saved.series.iloc[:0])
    f = live.forecast(saved2, panel, weather, until + pd.Timedelta(days=1),
                      live.series_for(panel, "Carrot", "Dambulla"))
    assert (f["confidence"] == NOT_MODELLED).all() and (f["point"] == f["p0"]).all()


def test_rows_for_the_predictions_table(monkeypatch):
    monkeypatch.setattr("govi.forecast.store.id_maps",
                        lambda s: ({"Carrot": 3}, {"Dambulla": 5}))
    preds = pd.DataFrame({"commodity": ["Carrot"], "variety": [""], "market": ["Dambulla"],
                          "issue_date": pd.to_datetime(["2025-01-02"]), "h": [7],
                          "target_date": pd.to_datetime(["2025-01-10"]), "p0": [100.0],
                          "y": [np.nan], "point": [104.0], "method": ["govi"],
                          **{f"{s}{c}": [100.0] for c in (50, 80, 90) for s in ("lo", "hi")}})
    (r,) = to_rows(preds, None, "run", "live", "v1", lag_days=1)
    assert r["commodity_id"] == 3 and r["market_id"] == 5 and r["horizon"] == 7
    assert r["cutoff_date"] == pd.Timestamp("2025-01-01").date()
    assert r["actual"] is None and r["confidence"] is None


def test_naive_conformal_ranges_are_calibrated():
    """The calibrated last-price ranges cover about as often as they say, on a random walk."""
    from govi.forecast.backtest import run_naive_conformal
    from govi.forecast.examples import build_examples
    from govi.forecast.features import build_features
    from govi.forecast.splits import walk_forward
    panel, weather = random_panel(n_days=900, seed=4), random_weather(n_days=900)
    ex = build_examples(panel, lag_days=1)
    X = build_features(ex, panel, weather)
    p = run_naive_conformal(ex, X, walk_forward(pd.Timestamp("2023-07-01"),
                                                pd.Timestamp("2024-06-10"), 1))
    assert (p["point"] == p["p0"]).all()
    for c in (50, 80, 90):
        cov = 100 * ((p["y"] >= p[f"lo{c}"]) & (p["y"] <= p[f"hi{c}"])).mean()
        assert abs(cov - c) < 4, (c, cov)
