"""Walk-forward backtest. Every method is scored on exactly the same rows.

Baselines with intervals:
- naive, seasonal_naive, rolling_mean_7: point baseline + 50/80/90% bands from the percentiles
  of that method's own errors over the year before the fold (split conformal).
- history_spread: the naive point + bands from the percentiles of the series' price
  changes over its whole history before the fold. This is the simple interval baseline the
  model's calibrated intervals must beat.
- naive_conformal: the naive point with ranges calibrated like the model's (track record,
  Mondrian, adaptive). The bot's fallback for crops where the model has no reliable gain.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from govi.forecast import model as gbm
from govi.forecast.baselines import POINT_BASELINES, point_forecasts
from govi.forecast.conformal import VOL_COL, track_record_bands
from govi.forecast.data import SERIES, modelable_series
from govi.forecast.examples import build_examples
from govi.forecast.features import GROUPS, build_features, columns
from govi.forecast.intervals import empirical_bands
from govi.forecast.metrics import summarize
from govi.forecast.results import ablation_table, skill_table
from govi.forecast.splits import Fold, walk_forward

KEY = [*SERIES, "issue_date", "h", "target_date"]
# months of earlier folds whose forecasts seed the track record used for the first ranges
WARMUP_MONTHS = 12
ACI_WARMUP_MONTHS = 6
NAIVE_CONFORMAL = "naive_conformal"


def run_baselines(ex: pd.DataFrame, panel: pd.DataFrame, folds: list[Fold]) -> pd.DataFrame:
    """Long frame: KEY + p0, y, method, point, lo/hi ranges, fold for every test row."""
    pts = point_forecasts(ex, panel)
    out = []
    for f in folds:
        test, cal, known = f.test(ex), f.cal(ex), f.known(ex)
        if not test.any():
            continue
        q = ex[test]
        for m in POINT_BASELINES:
            b = empirical_bands(ex[cal], pts.loc[cal, m], q, pts.loc[test, m])
            out.append(q[[*KEY, "p0", "y"]].join(b).assign(method=m, point=pts.loc[test, m],
                                                           fold=f.test_start))
        b = empirical_bands(ex[known], pts.loc[known, "naive"], q, pts.loc[test, "naive"])
        out.append(q[[*KEY, "p0", "y"]].assign(method="history_spread", point=q["p0"],
                                               fold=f.test_start).join(b))
    return pd.concat(out, ignore_index=True)


def run_model(ex: pd.DataFrame, X: pd.DataFrame, folds: list[Fold], name: str = "lgbm",
              drop: tuple[str, ...] = (), params: dict | None = None,
              rounds: int = gbm.N_ROUNDS, schemes: tuple[str, ...] = ("crop_vol",),
              adaptive: bool = True, scramble_seed: int | None = None
              ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Walk-forward predictions of the LightGBM model with ranges from its own track record.

    1. For every fold, plus WARMUP_MONTHS of earlier folds, fit on every row known at the fold
       start and forecast the fold's rows. These are genuine out-of-sample forecasts.
    2. Each week, the ranges come from the errors of those forecasts whose actual price was
       already published (Mondrian conformal), with the level nudged by adaptive conformal
       inference (see conformal.track_record_bands).
    Returns (predictions for the requested folds, feature importance per fold). With several
    schemes, each is a method named "name[scheme]".

    scramble_seed: leakage check. Shuffle the training labels of every fit, so features carry no
    information about the target. A clean pipeline then cannot beat the naive forecast.
    """
    cols = columns(X, drop)
    lag = folds[0].lag_days
    warm = walk_forward(folds[0].test_start - pd.DateOffset(months=WARMUP_MONTHS),
                        folds[0].test_start - pd.Timedelta(days=1), lag)
    track, imp = track_record(ex, X, [*warm, *folds], cols, params, rounds, scramble_seed)
    is_test = (track["issue_date"] >= folds[0].test_start).to_numpy()
    # ranges are also issued over the last ACI_WARMUP_MONTHS of warm-up, so the adaptive level
    # has settled by the first scored day
    banded = (track["issue_date"] >= folds[0].test_start
              - pd.DateOffset(months=ACI_WARMUP_MONTHS)).to_numpy()
    out = []
    for sch in schemes:
        b = track_record_bands(track, banded, lag, sch, adaptive=adaptive)
        label = name if len(schemes) == 1 else f"{name}[{sch}]"
        out.append(track[is_test].drop(columns="vol").join(b, how="left").assign(method=label))
    return pd.concat(out, ignore_index=True), imp[imp["fold"] >= folds[0].test_start]


def run_naive_conformal(ex: pd.DataFrame, X: pd.DataFrame, folds: list[Fold],
                        name: str = NAIVE_CONFORMAL) -> pd.DataFrame:
    """The last price as the forecast, with ranges calibrated exactly like the model's: weekly
    Mondrian conformal on the last price's own recent errors (crop x horizon x volatility level),
    with adaptive conformal inference. The calibrated version of the history-spread range."""
    lag = folds[0].lag_days
    t0 = folds[0].test_start - pd.DateOffset(months=WARMUP_MONTHS)
    rows = ((ex["issue_date"] >= t0) & (ex["issue_date"] <= folds[-1].test_end)).to_numpy()
    track = ex.loc[rows, [*KEY, "p0", "y"]].assign(
        point=ex.loc[rows, "p0"], vol=X.loc[rows, VOL_COL])
    track["fold"] = pd.NaT
    for f in folds:
        track.loc[f.test(track).to_numpy(), "fold"] = f.test_start
    banded = (track["issue_date"] >= folds[0].test_start
              - pd.DateOffset(months=ACI_WARMUP_MONTHS)).to_numpy()
    b = track_record_bands(track, banded, lag, gbm.CHOSEN["schemes"][0], adaptive=True)
    is_test = (track["issue_date"] >= folds[0].test_start).to_numpy()
    return track[is_test].drop(columns="vol").join(b, how="left").assign(method=name)


def track_record(ex: pd.DataFrame, X: pd.DataFrame, folds: list[Fold], cols: list[str],
                 params: dict | None = None, rounds: int = gbm.N_ROUNDS,
                 scramble_seed: int | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Out-of-sample forecasts of the model: for each fold, fit on every row known at its start
    and forecast its rows. Returns (KEY, p0, y, point, vol, fold) and feature importance."""
    rng = None if scramble_seed is None else np.random.default_rng(scramble_seed)
    pts, imp = [], []
    for f in folds:
        kn, te = f.known(ex), f.test(ex)
        if not te.any():
            continue
        z = gbm.target(ex[kn])
        if rng is not None:
            z = rng.permutation(z)
        m = gbm.fit(X.loc[kn, cols], z, params, rounds)
        pts.append(ex.loc[te, [*KEY, "p0", "y"]].assign(
            point=ex.loc[te, "p0"] * np.exp(gbm.predict(m, X.loc[te, cols])),
            vol=X.loc[te, VOL_COL], fold=f.test_start))
        imp.append(pd.DataFrame({"feature": m.feature_name(), "fold": f.test_start,
                                 "gain": m.feature_importance("gain")}))
    return pd.concat(pts, ignore_index=True), pd.concat(imp, ignore_index=True)


def prepare(panel: pd.DataFrame, weather: pd.DataFrame, lag_days: int
            ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Examples for the modelled series and their features (all periods, built once)."""
    ex = build_examples(panel, modelable_series(panel), lag_days=lag_days)
    return ex, build_features(ex, panel, weather)


def evaluate(panel: pd.DataFrame, ex: pd.DataFrame, X: pd.DataFrame, start: pd.Timestamp,
             end: pd.Timestamp, lag_days: int, ablation: bool = False
             ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Baselines and the chosen model (plus ablations if asked) over the period's folds."""
    folds = walk_forward(start, end, lag_days)
    preds = [run_baselines(ex, panel, folds), run_naive_conformal(ex, X, folds)]
    p, imp = run_model(ex, X, folds, "lgbm", **gbm.CHOSEN)
    preds.append(p)
    if ablation:
        for g in GROUPS:
            preds.append(run_model(ex, X, folds, f"lgbm-no-{g}", drop=(g,), **gbm.CHOSEN)[0])
    return pd.concat(preds, ignore_index=True), imp


def write_reports(preds: pd.DataFrame, out_dir: str | Path, name: str
                  ) -> dict[str, pd.DataFrame]:
    """Summary tables: overall by horizon and method, per crop, and (when the model and
    ablations are present) skill per crop and the ablation."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tables = {"overall": summarize(preds, ["h", "method"]),
              "by_crop": summarize(preds, ["commodity", "variety", "h", "method"])}
    methods = set(preds["method"])
    if {"lgbm", "naive", "history_spread"} <= methods:
        tables["skill"] = skill_table(preds)
    if any(m.startswith("lgbm-no-") for m in methods):
        tables["ablation"] = ablation_table(preds)
    for k, t in tables.items():
        t.to_csv(out / f"{name}_{k}.csv", index=False, float_format="%.3f")
    return tables
