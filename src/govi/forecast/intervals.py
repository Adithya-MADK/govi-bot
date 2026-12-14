"""Empirical (split-conformal) quantiles of past forecast errors, with a fallback hierarchy.

Errors are on the log scale, e = log(actual / forecast), so a quantile is a % band that works
for cheap and dear crops alike. A group with too few past errors falls back to the next, coarser
grouping (e.g. series -> crop -> horizon).

Ranges are produced at three levels: 50% ("likely"), 80% and 90%. A 90% range is
[forecast * exp(q05), forecast * exp(q95)] of the errors in the row's group.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from govi.forecast.data import SERIES

LEVELS = (50, 80, 90)
MIN_N = 30
SERIES_LEVELS = ([*SERIES, "h"], ["commodity", "variety", "h"], ["h"])


def conformal_quantile(x: np.ndarray, q: float) -> float:
    """Quantile with the split-conformal finite-sample correction (slightly wider for small n)."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if q >= 0.5:
        level = min(1.0, math.ceil((n + 1) * q) / n)
        return float(np.quantile(x, level, method="higher"))
    level = max(0.0, math.floor((n + 1) * q) / n)
    return float(np.quantile(x, level, method="lower"))


def lookup_quantile(hist: pd.DataFrame, values: pd.Series, query: pd.DataFrame, q: float,
                    min_n: int = MIN_N, levels=SERIES_LEVELS) -> pd.Series:
    """The q-quantile of `values` (aligned with hist) for each query row, most specific level
    with at least min_n values first."""
    out = pd.Series(np.nan, index=query.index)
    h = hist.assign(_v=np.asarray(values))
    for keys in levels:
        tab = h.groupby(list(keys))["_v"].agg(
            n="size", qv=lambda x, q=q: conformal_quantile(x.to_numpy(), q)).reset_index()
        tab = tab[tab["n"] >= min_n]
        m = query[list(keys)].merge(tab, on=list(keys), how="left")["qv"].to_numpy()
        out = out.fillna(pd.Series(m, index=query.index))
    return out


def bands(hist: pd.DataFrame, errors: pd.Series, query: pd.DataFrame, point: pd.Series,
          levels=SERIES_LEVELS, coverages=LEVELS) -> pd.DataFrame:
    """lo{c}/hi{c} columns around `point` for each coverage c, from past log errors.

    coverages: the levels c to produce, or a dict {c: level actually used} when the level is
    being adjusted (adaptive conformal), e.g. {90: 91.3}.
    """
    used = coverages if isinstance(coverages, dict) else {c: c for c in coverages}
    out = {}
    for c, eff in used.items():
        a = (100 - eff) / 200
        out[f"lo{c}"] = point * np.exp(lookup_quantile(hist, errors, query, a, levels=levels))
        out[f"hi{c}"] = point * np.exp(lookup_quantile(hist, errors, query, 1 - a, levels=levels))
    return pd.DataFrame(out, index=query.index)


def empirical_bands(hist: pd.DataFrame, hist_point: pd.Series, query: pd.DataFrame,
                    query_point: pd.Series, levels=SERIES_LEVELS) -> pd.DataFrame:
    """Bands from the spread of past errors log(y / hist_point)."""
    return bands(hist, np.log(hist["y"] / hist_point), query, query_point, levels)
