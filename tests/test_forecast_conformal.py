import numpy as np
import pandas as pd

from govi.forecast.conformal import mondrian_bands, vol_bins


def _frame(rng, n, crop, sd_calm, sd_wild):
    """A third of the rows each calm, middling and wild; the volatility feature tells them
    apart (so the three volatility levels line up with the three regimes)."""
    sd = np.array([sd_calm, (sd_calm + sd_wild) / 2, sd_wild])[rng.integers(0, 3, n)]
    return pd.DataFrame({"commodity": crop, "variety": "", "market": "m", "h": 1,
                         "y": 100 * np.exp(rng.normal(0, sd)), "vol": sd + rng.normal(0, 0.001, n)})


def _coverage(df, b, c=90):
    return 100 * ((df["y"] >= b[f"lo{c}"]) & (df["y"] <= b[f"hi{c}"])).mean()


def test_mondrian_keeps_coverage_for_a_volatile_crop_and_a_volatile_spell():
    rng = np.random.default_rng(3)
    cal = pd.concat([_frame(rng, 4000, "Potato", 0.02, 0.04),
                     _frame(rng, 4000, "Chilli", 0.10, 0.40)], ignore_index=True)
    new = pd.concat([_frame(rng, 20000, "Potato", 0.02, 0.04),
                     _frame(rng, 20000, "Chilli", 0.10, 0.40)], ignore_index=True)
    pc, pn = pd.Series(100.0, index=cal.index), pd.Series(100.0, index=new.index)
    res = {s: mondrian_bands(cal, pc, cal["vol"], new, pn, new["vol"], s)
           for s in ("global", "crop", "crop_vol")}
    chilli = (new["commodity"] == "Chilli").to_numpy()
    wild_chilli = chilli & (new["vol"] > 0.35).to_numpy()
    # one global band: fine on average, but volatile chilli is badly under-covered
    assert _coverage(new[chilli], res["global"][chilli]) < 85
    # per crop: chilli is covered on average, but not in its wild spells
    assert 88 <= _coverage(new[chilli], res["crop"][chilli]) <= 92
    assert _coverage(new[wild_chilli], res["crop"][wild_chilli]) < 85
    # per crop and volatility level: every cell is covered, and calm spells get narrow bands
    b = res["crop_vol"]
    for mask in (chilli, ~chilli, wild_chilli):
        assert 88 <= _coverage(new[mask], b[mask]) <= 92
    width = b["hi90"] - b["lo90"]
    calm_chilli = chilli & (new["vol"] < 0.15).to_numpy()
    assert width[calm_chilli].mean() < 0.5 * width[wild_chilli].mean()


def test_vol_bins_use_each_crops_own_terciles_and_put_missing_in_the_middle():
    cal = pd.DataFrame({"commodity": ["A"] * 6 + ["B"] * 6, "variety": ""})
    cal_vol = pd.Series([1, 2, 3, 4, 5, 6, 10, 20, 30, 40, 50, 60], dtype=float)
    q = pd.DataFrame({"commodity": ["A", "B", "B", "C"], "variety": ""})
    q_vol = pd.Series([6.0, 6.0, np.nan, 1.0])
    _, qb = vol_bins(cal, cal_vol, q, q_vol)
    assert qb.tolist() == [2, 0, 1, 1]   # high for A, low for B, missing and unknown crop -> mid


def _drifting_track(seed=0, n_days=700, per_day=12):
    """Forecast errors whose spread grows steadily from 5% to 30% over the period."""
    rng = np.random.default_rng(seed)
    days = pd.date_range("2022-01-01", periods=n_days)
    issue = np.repeat(days, per_day)
    sd = np.repeat(np.linspace(0.05, 0.30, n_days), per_day)
    return pd.DataFrame({"commodity": "A", "variety": "", "market": "m", "h": 1,
                         "issue_date": issue, "target_date": issue + pd.Timedelta(days=1),
                         "point": 100.0, "y": 100 * np.exp(rng.normal(0, sd)), "vol": np.nan})


def test_adaptive_conformal_keeps_coverage_when_volatility_keeps_rising():
    from govi.forecast.conformal import track_record_bands
    track = _drifting_track()
    q = (track["issue_date"] >= "2023-01-01").to_numpy()
    cov = {}
    for adaptive in (False, True):
        b = track_record_bands(track, q, lag_days=1, adaptive=adaptive)
        r = track[q].join(b)
        cov[adaptive] = 100 * ((r["y"] >= r["lo90"]) & (r["y"] <= r["hi90"])).mean()
    assert cov[False] < 85                 # a year-old pool of errors lags behind the drift
    assert abs(cov[True] - 90) < abs(cov[False] - 90) / 2
    assert 87 <= cov[True] <= 92
