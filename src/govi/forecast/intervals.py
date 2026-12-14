"""Empirical (split-conformal) quantiles of past forecast errors, with a fallback hierarchy.

Errors are on the log scale, e = log(actual / forecast), so a quantile is a % band that works
for cheap and dear crops alike. A series with too few past errors borrows its crop's errors
pooled over markets, then all crops' errors for that horizon.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from govi.forecast.data import SERIES

ALPHA = 0.10  # 90% intervals
MIN_N = 30
LEVELS = ([*SERIES, "h"], ["commodity", "variety", "h"], ["h"])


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
                    min_n: int = MIN_N, levels=LEVELS) -> pd.Series:
    """The q-quantile of `values` (aligned with hist) for each query row, most specific level
    with at least min_n values first."""
    out = pd.Series(np.nan, index=query.index)
    h = hist.assign(_v=values.to_numpy())
    for keys in levels:
        tab = h.groupby(list(keys))["_v"].agg(
            n="size", qv=lambda x, q=q: conformal_quantile(x.to_numpy(), q)).reset_index()
        tab = tab[tab["n"] >= min_n]
        m = query[list(keys)].merge(tab, on=list(keys), how="left")["qv"].to_numpy()
        out = out.fillna(pd.Series(m, index=query.index))
    return out


def empirical_interval(hist: pd.DataFrame, hist_point: pd.Series, query: pd.DataFrame,
                       query_point: pd.Series, alpha: float = ALPHA
                       ) -> tuple[pd.Series, pd.Series]:
    """(lo, hi) around query_point from the spread of past log errors log(y / hist_point)."""
    e = np.log(hist["y"] / hist_point)
    qlo = lookup_quantile(hist, e, query, alpha / 2)
    qhi = lookup_quantile(hist, e, query, 1 - alpha / 2)
    return query_point * np.exp(qlo), query_point * np.exp(qhi)
