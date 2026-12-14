"""Walk-forward backtest. Every method is scored on exactly the same rows.

Baselines with intervals:
- naive, seasonal_naive, rolling_mean_7: point baseline + a 90% band from the 5th-95th
  percentile of that method's own errors over the year before the fold (split conformal).
- history_spread: the naive point + a band from the 5th-95th percentile of the series' price
  changes over its whole history before the fold. This is the simple interval baseline the
  model's calibrated intervals must beat.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from govi.forecast.baselines import POINT_BASELINES, point_forecasts
from govi.forecast.data import SERIES, modelable_series
from govi.forecast.examples import build_examples
from govi.forecast.intervals import empirical_interval
from govi.forecast.metrics import summarize
from govi.forecast.splits import Fold, walk_forward

KEY = [*SERIES, "issue_date", "h", "target_date"]


def run_baselines(ex: pd.DataFrame, panel: pd.DataFrame, folds: list[Fold]) -> pd.DataFrame:
    """Long frame: KEY + p0, y, method, point, lo, hi, fold for every test row of every fold."""
    pts = point_forecasts(ex, panel)
    out = []
    for f in folds:
        test, cal, known = f.test(ex), f.cal(ex), f.known(ex)
        if not test.any():
            continue
        q = ex[test]
        for m in POINT_BASELINES:
            lo, hi = empirical_interval(ex[cal], pts.loc[cal, m], q, pts.loc[test, m])
            out.append(q[[*KEY, "p0", "y"]].assign(method=m, point=pts.loc[test, m], lo=lo, hi=hi,
                                                   fold=f.test_start))
        lo, hi = empirical_interval(ex[known], pts.loc[known, "naive"], q, pts.loc[test, "naive"])
        out.append(q[[*KEY, "p0", "y"]].assign(method="history_spread", point=q["p0"], lo=lo,
                                               hi=hi, fold=f.test_start))
    return pd.concat(out, ignore_index=True)


def evaluate(panel: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, lag_days: int
             ) -> pd.DataFrame:
    """Build examples for the modelled series and run every method over the period's folds."""
    ex = build_examples(panel, modelable_series(panel), lag_days=lag_days)
    return run_baselines(ex, panel, walk_forward(start, end, lag_days))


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
