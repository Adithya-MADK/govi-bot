"""Evaluation metrics for point forecasts and 50/80/90% ranges.

Input: a predictions frame with columns y (actual), p0 (last known price), point and
lo{c}/hi{c} range columns.

- MAE (Rs/kg) and MAPE (%): size of the miss.
- Direction accuracy: of the days the price really moved and the method called a move, the share
  where up/down was right. `direction_calls` says how often it called a move at all (the naive
  forecast never does, so it has no direction accuracy).
- For each range level c in 50/80/90 (columns lo{c}, hi{c}):
  - coverage{c}: share of actuals inside the range; the target is c%.
  - width{c} (Rs/kg) and width_pct{c} (% of the forecast): mean range width.
  - interval_score_pct{c} (Winkler, as % of actual): width plus 2/alpha times the miss for
    actuals outside the range (alpha = 1 - c/100). Lower is better; it rewards narrow ranges
    only if they still cover.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

LEVELS = (50, 80, 90)


def metrics(d: pd.DataFrame) -> dict[str, float]:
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
    for c in LEVELS:
        if f"lo{c}" not in d or d[f"lo{c}"].isna().any():
            continue
        lo, hi, alpha = d[f"lo{c}"].to_numpy(), d[f"hi{c}"].to_numpy(), 1 - c / 100
        score = (hi - lo) + 2 / alpha * (np.maximum(lo - y, 0) + np.maximum(y - hi, 0))
        out |= {
            f"coverage{c}": float(100 * ((y >= lo) & (y <= hi)).mean()),
            f"width{c}": float((hi - lo).mean()),
            f"width_pct{c}": float(100 * ((hi - lo) / pt).mean()),
            f"interval_score_pct{c}": float(100 * (score / y).mean()),
        }
    return out


def summarize(preds: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    rows = [{**dict(zip(by, k if isinstance(k, tuple) else (k,), strict=True)), **metrics(g)}
            for k, g in preds.groupby(by, sort=True)]
    return pd.DataFrame(rows)
