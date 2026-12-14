"""Walk-forward backtest. Every method is scored on exactly the same rows.

Baselines with intervals:
- naive, seasonal_naive, rolling_mean_7: point baseline + 50/80/90% bands from the percentiles
  of that method's own errors over the year before the fold (split conformal).
- history_spread: the naive point + bands from the percentiles of the series' price
  changes over its whole history before the fold. This is the simple interval baseline the
  model's calibrated intervals must beat.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from govi.forecast import model as gbm
from govi.forecast.baselines import POINT_BASELINES, point_forecasts
from govi.forecast.conformal import VOL_COL, mondrian_bands
from govi.forecast.data import SERIES, modelable_series
from govi.forecast.examples import build_examples
from govi.forecast.features import GROUPS, build_features, columns
from govi.forecast.intervals import empirical_bands
from govi.forecast.metrics import summarize
from govi.forecast.splits import Fold, walk_forward

KEY = [*SERIES, "issue_date", "h", "target_date"]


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
              rounds: int = gbm.N_ROUNDS, schemes: tuple[str, ...] = ("crop_vol",)
              ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Walk-forward predictions of the LightGBM model with Mondrian-conformal ranges.

    Per fold, two fits:
    - a calibration model on `train` rows; its errors on the `cal` window set the range widths;
    - a final model on every `known` row; it makes the test forecasts.
    Returns (predictions, feature importance per fold). With several schemes, each is a method
    named "name[scheme]".
    """
    cols = columns(X, drop)
    out, imp = [], []
    for f in folds:
        tr, ca, kn, te = f.train(ex), f.cal(ex), f.known(ex), f.test(ex)
        if not te.any():
            continue
        m_cal = gbm.fit(X.loc[tr, cols], gbm.target(ex[tr]), params, rounds)
        cal_point = ex.loc[ca, "p0"] * np.exp(gbm.predict(m_cal, X.loc[ca, cols]))
        m = gbm.fit(X.loc[kn, cols], gbm.target(ex[kn]), params, rounds)
        point = ex.loc[te, "p0"] * np.exp(gbm.predict(m, X.loc[te, cols]))
        imp.append(pd.DataFrame({"feature": m.feature_name(), "fold": f.test_start,
                                 "gain": m.feature_importance("gain")}))
        for sch in schemes:
            b = mondrian_bands(ex[ca], cal_point, X.loc[ca, VOL_COL], ex[te], point,
                               X.loc[te, VOL_COL], sch)
            label = name if len(schemes) == 1 else f"{name}[{sch}]"
            out.append(ex.loc[te, [*KEY, "p0", "y"]].join(b)
                       .assign(method=label, point=point, fold=f.test_start))
    return pd.concat(out, ignore_index=True), pd.concat(imp, ignore_index=True)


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
    preds = [run_baselines(ex, panel, folds)]
    p, imp = run_model(ex, X, folds, "lgbm", **gbm.CHOSEN)
    preds.append(p)
    if ablation:
        for g in GROUPS:
            preds.append(run_model(ex, X, folds, f"lgbm-no-{g}", drop=(g,), **gbm.CHOSEN)[0])
    return pd.concat(preds, ignore_index=True), imp


def write_reports(preds: pd.DataFrame, out_dir: str | Path, name: str
                  ) -> dict[str, pd.DataFrame]:
    """Summary tables: overall by horizon and method, and per crop."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tables = {"overall": summarize(preds, ["h", "method"]),
              "by_crop": summarize(preds, ["commodity", "variety", "h", "method"])}
    for k, t in tables.items():
        t.to_csv(out / f"{name}_{k}.csv", index=False, float_format="%.3f")
    return tables
