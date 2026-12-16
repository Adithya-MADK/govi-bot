"""Train the final model and answer live forecasts, the same way the backtest scored them.

`train` (govi train), with `until` = the newest price date to learn from:
1. Fit the LightGBM model on every forecast example whose target price is dated <= until.
2. Rebuild its track record: walk-forward forecasts over the last TRACK_MONTHS, each from a
   model that had not seen it (exactly as in the backtest). Ranges are calibrated on these
   errors, and the adaptive levels are replayed over the last ACI_MONTHS to get today's.
3. Save to models/<version>/: model.txt, track.csv.gz, policy.csv, manifest.json.

`forecast` (govi predict): for an issue date D, with prices known up to D - lag, give the next 1
and 7 market days' point and 50/80/90% ranges. The per-crop policy (chosen on 2022-24 dev
results) decides whether that comes from the model or from the last price with its own
calibrated range (same conformal step, on the last price's recent errors).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from govi.forecast import model as gbm
from govi.forecast.backtest import KEY, track_record
from govi.forecast.calendar import holiday_table
from govi.forecast.conformal import VOL_COL, aci_state, effective_levels, mondrian_bands
from govi.forecast.data import SERIES, modelable_series
from govi.forecast.examples import HORIZONS, MAX_AGE_DAYS, MAX_TARGET_GAP, build_examples
from govi.forecast.features import build_features, columns
from govi.forecast.policy import BAND_COLS, FALLBACK_RANGE, NOT_MODELLED, lookup
from govi.forecast.splits import walk_forward

MODELS_DIR = Path("models")
TRACK_MONTHS = 18   # 12 months of calibration errors + 6 months to settle the adaptive levels
ACI_MONTHS = 6
STALE_DAYS = 14     # warn when the model is older than this at the issue date
SCHEME = gbm.CHOSEN["schemes"][0]


def naive_track(track: pd.DataFrame) -> pd.DataFrame:
    """The track record of the last-price forecast over the same rows: point = p0."""
    return track.assign(point=track["p0"])


def version_name(until: pd.Timestamp, lag_days: int) -> str:
    return f"{until:%Y-%m-%d}-lag{lag_days}"


def train(panel: pd.DataFrame, weather: pd.DataFrame, policy: pd.DataFrame, lag_days: int,
          until: pd.Timestamp | None = None, out_dir: Path = MODELS_DIR, log=print) -> Path:
    until = pd.Timestamp(until or panel["date"].max())
    p, w = panel[panel["date"] <= until], weather[weather["date"] <= until]
    series = modelable_series(panel)
    log(f"building examples and features up to {until.date()} for {len(series)} series")
    ex = build_examples(p, series, lag_days=lag_days)
    markets = sorted(p["market"].unique())
    crops = sorted(set(p["commodity"] + "|" + p["variety"]))
    X = build_features(ex, p, w, markets=markets, crops=crops)
    cols = columns(X)
    params, rounds = gbm.CHOSEN["params"], gbm.CHOSEN["rounds"]

    log(f"fitting the final model on {len(ex):,} examples")
    final = gbm.fit(X[cols], gbm.target(ex), params, rounds)

    log(f"rebuilding the track record over the last {TRACK_MONTHS} months")
    t0 = until - pd.DateOffset(months=TRACK_MONTHS) + pd.Timedelta(days=1)
    track, _ = track_record(ex, X, walk_forward(t0, until, lag_days), cols, params, rounds)
    track = track[track["target_date"] <= until]
    replay = (track["issue_date"] > until - pd.DateOffset(months=ACI_MONTHS)).to_numpy()
    shift = aci_state(track, replay, lag_days, until, SCHEME)
    shift_naive = aci_state(naive_track(track), replay, lag_days, until, SCHEME)

    version = version_name(until, lag_days)
    d = Path(out_dir) / version
    d.mkdir(parents=True, exist_ok=True)
    final.save_model(d / "model.txt")
    track.drop(columns=["fold"]).to_csv(d / "track.csv.gz", index=False)
    policy.to_csv(d / "policy.csv", index=False)
    series.to_csv(d / "series.csv", index=False)
    manifest = {
        "version": version, "until": str(until.date()), "lag_days": lag_days,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "n_examples": len(ex), "n_series": len(series), "features": cols,
        "markets": markets, "crops": crops, "params": {**gbm.PARAMS, **params},
        "rounds": rounds, "scheme": SCHEME, "track_rows": len(track),
        "aci_shift": [{"h": int(h), "level": int(c), "shift_pp": round(s, 3)}
                      for (h, c), s in sorted(shift.items())],
        "aci_shift_naive": [{"h": int(h), "level": int(c), "shift_pp": round(s, 3)}
                            for (h, c), s in sorted(shift_naive.items())],
    }
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (Path(out_dir) / "LATEST").write_text(version, encoding="utf-8")
    log(f"saved {d}")
    return d


@dataclass
class Saved:
    dir: Path
    manifest: dict
    model: lgb.Booster
    track: pd.DataFrame
    policy: pd.DataFrame
    series: pd.DataFrame

    @property
    def until(self) -> pd.Timestamp:
        return pd.Timestamp(self.manifest["until"])

    @property
    def shift(self) -> dict[tuple[int, int], float]:
        return {(r["h"], r["level"]): r["shift_pp"] for r in self.manifest["aci_shift"]}

    @property
    def shift_naive(self) -> dict[tuple[int, int], float]:
        return {(r["h"], r["level"]): r["shift_pp"] for r in self.manifest["aci_shift_naive"]}


def load(version: str | None = None, models_dir: Path = MODELS_DIR) -> Saved:
    models_dir = Path(models_dir)
    if version is None:
        latest = models_dir / "LATEST"
        if not latest.exists():
            raise FileNotFoundError("no trained model: run `govi train` first")
        version = latest.read_text(encoding="utf-8").strip()
    d = models_dir / version
    read = lambda f: pd.read_csv(d / f, keep_default_na=False, na_values=[""])  # noqa: E731
    track = read("track.csv.gz")
    for c in ("issue_date", "target_date"):
        track[c] = pd.to_datetime(track[c])
    policy, series = read("policy.csv"), read("series.csv")
    for t in (track, policy, series):
        t["variety"] = t["variety"].fillna("")
    return Saved(d, json.loads((d / "manifest.json").read_text(encoding="utf-8")),
                 lgb.Booster(model_file=str(d / "model.txt")), track, policy, series)


def next_trading_days(panel: pd.DataFrame, market: str, issue: pd.Timestamp, n: int
                      ) -> list[pd.Timestamp]:
    """The market's next n trading days after the issue date. Days already in the data are used
    as they are; beyond the data, they are projected: weekdays the market traded on at least half
    the time over its last year, skipping public holidays if it usually closes on them."""
    days = sorted(panel.loc[(panel["market"] == market), "date"].unique())
    days = [pd.Timestamp(x) for x in days]
    out = [x for x in days if x > issue][:n]
    if len(out) == n:
        return out
    recent = pd.DatetimeIndex([x for x in days if x > days[-1] - pd.Timedelta(days=365)])
    all_days = pd.date_range(recent.min(), days[-1])
    open_share = (pd.Series(all_days.isin(recent), index=all_days)
                  .groupby(all_days.day_of_week).mean())
    open_dows = set(open_share[open_share >= 0.5].index)
    hol = set(holiday_table()["date"])
    traded_hol = [x for x in all_days if x in hol and x.day_of_week in open_dows]
    closes_on_holidays = bool(traded_hol) and np.mean([x in set(recent) for x in traded_hol]) < 0.5
    d = max([issue, *out])
    while len(out) < n:
        d += pd.Timedelta(days=1)
        if d.day_of_week in open_dows and not (closes_on_holidays and d in hol):
            out.append(d)
    return out


def forecast(saved: Saved, panel: pd.DataFrame, weather: pd.DataFrame, issue: pd.Timestamp,
             series: pd.DataFrame, horizons: tuple[int, ...] = HORIZONS) -> pd.DataFrame:
    """One row per series and horizon: point, lo/hi 50/80/90, method sources and confidence.
    Uses only prices dated <= issue - lag (and the actual price, if already in the data, is
    attached for comparison)."""
    lag = saved.manifest["lag_days"]
    cutoff = issue - pd.Timedelta(days=lag)
    p, w = panel[panel["date"] <= cutoff], weather[weather["date"] <= cutoff]
    rows = []
    for s in series.itertuples(index=False):
        obs = p[(p["commodity"] == s.commodity) & (p["variety"] == s.variety)
                & (p["market"] == s.market)]
        if obs.empty or (cutoff - obs["date"].max()).days > MAX_AGE_DAYS:
            continue
        last = obs.loc[obs["date"].idxmax()]
        targets = next_trading_days(panel, s.market, issue, max(horizons))
        for h in horizons:
            rows.append({"commodity": s.commodity, "variety": s.variety, "market": s.market,
                         "issue_date": issue, "cutoff": cutoff, "h": h,
                         "target_date": targets[h - 1], "info_date": last["date"],
                         "p0": float(last["mid"]), "y": np.nan})
    if not rows:
        return pd.DataFrame()
    ex = pd.DataFrame(rows)
    actual = panel[[*SERIES, "date", "mid"]].rename(columns={"date": "target_date"})
    ex["y"] = ex[[*SERIES, "target_date"]].merge(actual, how="left", on=[*SERIES, "target_date"]
                                                 )["mid"].to_numpy()
    ex["gap_ok"] = [(t - issue).days <= MAX_TARGET_GAP[h]
                    for t, h in zip(ex["target_date"], ex["h"], strict=True)]

    m = saved.manifest
    X = build_features(ex, p, w, markets=m["markets"], crops=m["crops"])
    X = X.reindex(columns=m["features"])
    ex["model_point"] = ex["p0"] * np.exp(gbm.predict(saved.model, X))
    ex["vol"] = X[VOL_COL].to_numpy()

    # model ranges: Mondrian conformal on the saved track record, at today's adaptive levels
    tr = saved.track
    hist = tr[(tr["target_date"] <= cutoff)
              & (tr["issue_date"] >= issue - pd.Timedelta(days=365))]
    model_b = pd.concat([
        mondrian_bands(hist, hist["point"], hist["vol"], q, q["model_point"], q["vol"], SCHEME,
                       coverages=effective_levels(saved.shift, h))
        for h, q in ex.groupby("h")]).loc[ex.index]

    # fallback ranges: the same conformal step on the last price's own recent errors
    nh = naive_track(hist)
    naive_b = pd.concat([
        mondrian_bands(nh, nh["point"], nh["vol"], q, q["p0"], q["vol"], SCHEME,
                       coverages=effective_levels(saved.shift_naive, h))
        for h, q in ex.groupby("h")]).loc[ex.index]

    known_series = set(map(tuple, saved.series[SERIES].to_numpy()))
    out = []
    for i, r in ex.iterrows():
        pol = lookup(saved.policy, r["commodity"], r["variety"], int(r["h"]))
        if (r["commodity"], r["variety"], r["market"]) not in known_series:
            pol = {"point": "naive", "range": FALLBACK_RANGE, "confidence": NOT_MODELLED}
        b = model_b.loc[i] if pol["range"] == "model" else naive_b.loc[i]
        out.append({**{k: r[k] for k in [*KEY, "cutoff", "info_date", "p0", "y", "gap_ok"]},
                    "point": r["model_point"] if pol["point"] == "model" else r["p0"],
                    **{c: b[c] for c in BAND_COLS},
                    "point_source": pol["point"], "range_source": pol["range"],
                    "confidence": pol["confidence"], "model_point": r["model_point"]})
    return pd.DataFrame(out)


def series_for(panel: pd.DataFrame, crop: str, market: str, variety: str | None = None
               ) -> pd.DataFrame:
    """Series matching a user's crop and market names (all varieties unless one is given).
    'Potato' matches 'Potato (Local)' and 'Potato (Imported)'."""
    from govi.forecast.data import MARKET_RENAME
    from govi.normalise import match_commodity, match_market

    names = set(panel["commodity"])
    mc = match_commodity(crop)
    base = mc["name"] if mc else crop.strip()
    hits = {c for c in names if c.lower() == base.lower()} or \
        {c for c in names if c.lower().startswith(base.lower() + " (")}
    if not hits:
        raise ValueError(f"unknown crop {crop!r}; known: {', '.join(sorted(names))}")
    mm = match_market(market)
    mname = MARKET_RENAME.get(mm["name"], mm["name"]) if mm else market.strip()
    markets = set(panel["market"])
    mhit = [x for x in markets if x.lower() == mname.lower()]
    if not mhit:
        raise ValueError(f"unknown market {market!r}; known: {', '.join(sorted(markets))}")
    s = panel.loc[panel["commodity"].isin(hits) & (panel["market"] == mhit[0]), SERIES] \
        .drop_duplicates()
    if variety is not None:
        s = s[s["variety"].str.lower() == variety.lower()]
    if s.empty:
        raise ValueError(f"no prices for {crop} at {mhit[0]}")
    return s.sort_values(SERIES).reset_index(drop=True)

