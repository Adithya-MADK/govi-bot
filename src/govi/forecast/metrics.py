"""Evaluation metrics for point forecasts and 90% intervals.

Input: a predictions frame with columns y (actual), p0 (last known price), point, lo, hi.

- MAE (Rs/kg) and MAPE (%): size of the miss.
- Direction accuracy: of the days the price really moved and the method called a move, the share
  where up/down was right. `direction_calls` says how often it called a move at all (the naive
  forecast never does, so it has no direction accuracy).
- Coverage: share of actuals inside [lo, hi]; the target is 90%.
- Width: mean interval width, in Rs/kg and as % of the forecast.
- Interval score (Winkler, as % of actual): width plus a penalty of 2/alpha times the miss for
  actuals outside the interval. Lower is better; it rewards narrow intervals only if they cover.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

ALPHA = 0.10


def metrics(d: pd.DataFrame, alpha: float = ALPHA) -> dict[str, float]:
    y, p0, pt = d["y"].to_numpy(), d["p0"].to_numpy(), d["point"].to_numpy()
    err = np.abs(y - pt)
    actual, called = np.sign(y - p0), np.sign(pt - p0)
    moved = actual != 0
    scored = moved & (called != 0)
    out = {
        "n": len(d),
        "mae": float(err.mean()),
        "mape": float(100 * (err / y).mean()),
        "direction_acc": float(100 * (called[scored] == actual[scored]).mean())
        if scored.any() else np.nan,
        "direction_calls": float(100 * scored.sum() / moved.sum()) if moved.any() else np.nan,
    }
    if {"lo", "hi"} <= set(d.columns) and d["lo"].notna().all():
        lo, hi = d["lo"].to_numpy(), d["hi"].to_numpy()
        score = (hi - lo) + 2 / alpha * (np.maximum(lo - y, 0) + np.maximum(y - hi, 0))
        out |= {
            "coverage": float(100 * ((y >= lo) & (y <= hi)).mean()),
            "width": float((hi - lo).mean()),
            "width_pct": float(100 * ((hi - lo) / pt).mean()),
            "interval_score_pct": float(100 * (score / y).mean()),
        }
    return out


def summarize(preds: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    rows = [{**dict(zip(by, k if isinstance(k, tuple) else (k,), strict=True)), **metrics(g)}
            for k, g in preds.groupby(by, sort=True)]
    return pd.DataFrame(rows)
