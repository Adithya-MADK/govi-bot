"""Model features for each forecast example, in four groups (plus a base set that is always on).

Every price or weather feature is computed from data dated on or before the example's cutoff
(issue date minus the publication lag). Calendar features describe the target date, which is
fine: holidays are known in advance.

- base:     crop, market, horizon, days from cutoff to target, age of the last price, price level.
- own:      the series' own history: changes over the last 1-28 observations, distance from its
            7/28/91/365-day average, recent volatility, distance from the 28-day min/max, the
            published min-max spread, and how many prices it had in the last 28 days.
- cross:    the same crop in every other market: its latest price relative to ours and its
            latest changes, plus the average over all other markets.
- calendar: target weekday, month, season, holidays/Poya, days to Avurudu and Christmas.
- weather:  rainfall in the 10 growing areas over the last 7 and 30 days, and the 30-day totals
            one and two months earlier (crops planted or damaged then are harvested now).

The model learns z = log(y / p0): the change from the last known price.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from govi.forecast.calendar import calendar_features
from govi.forecast.data import SERIES
from govi.forecast.examples import MAX_AGE_DAYS, asof

OWN_LAGS = (1, 2, 3, 5, 7, 14, 28)
WINDOWS = ("7D", "28D", "91D", "365D")
CROSS_TOLERANCE_DAYS = 3
GROUPS = ("own", "cross", "calendar", "weather")
CATEGORICAL = ("crop", "market")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def series_state(panel: pd.DataFrame) -> pd.DataFrame:
    """Per-series features as of each observation date, using that and earlier observations."""
    p = panel.sort_values([*SERIES, "date"])[[*SERIES, "date", "lo", "hi", "mid"]].copy()
    p["date"] = p["date"].astype("datetime64[ns]")
    p["lp"] = np.log(p["mid"])
    g = p.groupby(SERIES, sort=False)["lp"]
    for k in OWN_LAGS:
        p[f"own_r{k}"] = p["lp"] - g.shift(k)
    p["own_spread"] = np.log(p["hi"] / p["lo"])
    p["_d1"] = p["lp"] - g.shift(1)

    def windows(df: pd.DataFrame) -> pd.DataFrame:
        s = df.set_index("date")
        out = {f"own_dev_{w}": s["lp"] - s["lp"].rolling(w).mean() for w in WINDOWS}
        out["own_vol_28D"] = s["_d1"].rolling("28D", min_periods=5).std()
        out["own_vol_91D"] = s["_d1"].rolling("91D", min_periods=10).std()
        out["own_from_min_28D"] = s["lp"] - s["lp"].rolling("28D").min()
        out["own_from_max_28D"] = s["lp"] - s["lp"].rolling("28D").max()
        out["own_n_28D"] = s["lp"].rolling("28D").count()
        return pd.DataFrame({k: v.to_numpy() for k, v in out.items()}, index=df.index)

    w = pd.concat([windows(df) for _, df in p.groupby(SERIES, sort=False)])
    return p.join(w).drop(columns=["_d1", "lo", "hi", "mid"])


def weather_state(weather: pd.DataFrame) -> pd.DataFrame:
    """One row per date: rainfall sums per growing area, each using days <= that date."""
    out = []
    for loc, df in weather.groupby("location"):
        s = df.set_index(df["date"].astype("datetime64[ns]"))["rain_mm"].asfreq("D")
        r30 = s.rolling(30, min_periods=25).sum()
        n = _slug(loc)
        out.append(pd.DataFrame({f"w_{n}_rain7": s.rolling(7, min_periods=6).sum(),
                                 f"w_{n}_rain30": r30,
                                 f"w_{n}_rain30_lag30": r30.shift(30),
                                 f"w_{n}_rain30_lag60": r30.shift(60)}))
    return pd.concat(out, axis=1).rename_axis("date").reset_index()


def build_features(ex: pd.DataFrame, panel: pd.DataFrame, weather: pd.DataFrame,
                   markets: list[str] | None = None, crops: list[str] | None = None
                   ) -> pd.DataFrame:
    """Feature matrix aligned with ex (same index). Columns are prefixed by group:
    own_, x_ (cross), cal_, w_ (weather); the rest are base features."""
    markets = markets or sorted(panel["market"].unique())
    state = series_state(panel)
    left = ex[[*SERIES, "cutoff"]].copy()
    left["_row"] = np.arange(len(ex))

    own = asof(left, state.rename(columns={"date": "state_date"}), "cutoff", "state_date",
               SERIES, MAX_AGE_DAYS).sort_values("_row")
    lp0 = own["lp"].to_numpy()

    crop_names = (ex["commodity"] + "|" + ex["variety"]).to_numpy()
    crops = crops or sorted(set(panel["commodity"] + "|" + panel["variety"]))
    X = pd.DataFrame({
        "crop": pd.Categorical(crop_names, categories=crops),
        "market": pd.Categorical(ex["market"].to_numpy(), categories=markets),
        "h": ex["h"].to_numpy(),
        "gap_days": (ex["target_date"] - ex["cutoff"]).dt.days.to_numpy(),
        "age_days": (ex["cutoff"] - ex["info_date"]).dt.days.to_numpy(),
        "log_p0": np.log(ex["p0"].to_numpy()),
    })
    own_cols = [c for c in own.columns if c.startswith("own_")]
    for c in own_cols:
        X[c] = own[c].to_numpy()

    # cross-market: same crop and variety, other markets, latest price <= cutoff (max 3 days old)
    ckey = ["commodity", "variety"]
    devs, r1s = [], []
    for m in markets:
        sm = state.loc[state["market"] == m, [*ckey, "date", "lp", "own_r1", "own_r5"]]
        j = asof(left[[*ckey, "cutoff", "_row", "market"]], sm.rename(columns={"date": "x_date"}),
                 "cutoff", "x_date", ckey, CROSS_TOLERANCE_DAYS).sort_values("_row")
        same = (j["market"] == m).to_numpy()
        n = _slug(m)
        dev = np.where(same, np.nan, j["lp"].to_numpy() - lp0)
        r1 = np.where(same, np.nan, j["own_r1"].to_numpy())
        X[f"x_{n}_dev"] = dev
        X[f"x_{n}_r1"] = r1
        X[f"x_{n}_r5"] = np.where(same, np.nan, j["own_r5"].to_numpy())
        devs.append(dev)
        r1s.append(r1)
    with np.errstate(all="ignore"):
        X["x_mean_dev"] = np.nanmean(np.vstack(devs), axis=0)
        X["x_mean_r1"] = np.nanmean(np.vstack(r1s), axis=0)
        X["x_n_markets"] = np.sum(~np.isnan(np.vstack(devs)), axis=0)

    cal = calendar_features(ex["target_date"], ex["cutoff"])
    for c in cal.columns:
        X[c] = cal[c].to_numpy()

    ws = weather_state(weather)
    wj = pd.DataFrame({"date": ex["cutoff"].astype("datetime64[ns]").to_numpy()}) \
        .merge(ws, on="date", how="left")
    for c in ws.columns.drop("date"):
        X[c] = wj[c].to_numpy()

    X.index = ex.index
    num = X.columns.difference(list(CATEGORICAL))
    X[num] = X[num].astype("float32")
    return X


def group_of(col: str) -> str:
    for prefix, g in (("own_", "own"), ("x_", "cross"), ("cal_", "calendar"), ("w_", "weather")):
        if col.startswith(prefix):
            return g
    return "base"


def columns(X: pd.DataFrame, drop: tuple[str, ...] = ()) -> list[str]:
    """Feature columns, without the groups named in drop (for the ablation)."""
    return [c for c in X.columns if group_of(c) not in drop]
