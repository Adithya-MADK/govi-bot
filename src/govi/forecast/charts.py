"""Result charts for the README (docs/img), from the 2025-26 test backtest."""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from govi.forecast import plots
from govi.forecast.policy import LOW_CONFIDENCE

BLUE, ORANGE = plots.SERIES[0], plots.SERIES[1]
# nested ranges: light -> dark steps of the blue ramp (90% widest and lightest)
BAND_COLORS = {90: "#cce3fd", 80: "#84b9f3", 50: "#338ced"}


def _crop_label(c: str, v: str) -> str:
    return f"{c} ({v})" if v else c


def fan_chart(govi: pd.DataFrame, crop: str, market: str, path: Path,
              since: str = "2026-06-01") -> Path:
    """Forecast vs actual for one series: 50/80/90% ranges, point and actual, per horizon."""
    plots.style()
    s = govi[(govi["commodity"] == crop) & (govi["market"] == market)
             & (govi["target_date"] >= since)].sort_values("target_date")
    fig, axes = plt.subplots(2, 1, figsize=(10, 6.4), sharex=True, sharey=True)
    for ax, h in zip(axes, (1, 7), strict=True):
        d = s[s["h"] == h]
        t = d["target_date"]
        for c in (90, 80, 50):
            ax.fill_between(t, d[f"lo{c}"], d[f"hi{c}"], color=BAND_COLORS[c], lw=0,
                            step="mid", label=f"{c}% range")
        ax.plot(t, d["point"], color="#0e3d7e", lw=1.2, label="forecast")
        inside = (d["y"] >= d["lo90"]) & (d["y"] <= d["hi90"])
        ax.plot(t, d["y"], color=ORANGE, lw=1.2, label="actual")
        ax.scatter(t[~inside], d.loc[~inside, "y"], s=22, color=ORANGE, zorder=3,
                   edgecolor=plots.SURFACE, linewidth=1, label="actual outside 90% range")
        cov = 100 * inside.mean()
        ax.set_title(f"{h} market day{'s' if h > 1 else ''} ahead: actual inside the 90% range "
                     f"{cov:.0f}% of the time", fontsize=10, fontweight="normal")
        ax.set_ylabel("Rs per kg (mid price)")
    axes[0].legend(ncol=6, loc="lower left", bbox_to_anchor=(0, 1.12))
    fig.suptitle(f"{crop} at {market}: forecasts vs actual prices, {since[:7]} to "
                 f"{s['target_date'].max():%Y-%m}", x=0.07, ha="left", y=0.99,
                 fontsize=12, fontweight="bold")
    fig.tight_layout()
    return plots.save(fig, path)


def coverage_width_chart(skill: pd.DataFrame, path: Path) -> Path:
    """Per crop: 90% coverage (should sit near 90) and 90% range width, at both horizons.
    Hollow markers: the crop gets the last price with its calibrated range."""
    plots.style()
    t = skill.assign(crop=[_crop_label(c, v) for c, v in zip(skill["commodity"],
                                                               skill["variety"], strict=True)])
    order = t[t["h"] == 7].sort_values("width_pct90_model")["crop"].tolist()
    y = {c: i for i, c in enumerate(order)}
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 9), sharey=True,
                                 gridspec_kw={"width_ratios": [1, 1.3]})
    a1.axvspan(88, 92, color="#f0f0f0", lw=0)
    a1.axvline(90, color=plots.TEXT2, lw=1)
    for h, color, dy in ((1, BLUE, -0.15), (7, ORANGE, 0.15)):
        d = t[t["h"] == h]
        rows = np.array([y[c] for c in d["crop"]]) + dy
        hollow = (d["confidence"] == LOW_CONFIDENCE).to_numpy()
        for ax, col, scale in ((a1, "coverage90_model", 1), (a2, "width_pct90_model", 0.5)):
            v = d[col].to_numpy() * scale
            ax.scatter(v[~hollow], rows[~hollow], s=36, color=color,
                       edgecolor=plots.SURFACE, linewidth=1.5,
                       label=f"{h} day{'s' if h > 1 else ''} ahead" if ax is a1 else None)
            ax.scatter(v[hollow], rows[hollow], s=36, facecolor=plots.SURFACE, edgecolor=color,
                       linewidth=1.5)
    a1.set_yticks(range(len(order)), order)
    a1.set_xlim(84, 96)
    a1.set_xlabel("% of actual prices inside the 90% range (target 90)")
    a2.set_xlabel("90% range half-width, ± % of the price")
    a1.set_title("Coverage per crop")
    a2.set_title("Range width per crop")
    a1.scatter([], [], s=36, facecolor=plots.SURFACE, edgecolor=plots.TEXT2,
               label="last price + its calibrated range")
    a1.legend(loc="lower left", bbox_to_anchor=(0, -0.13), ncol=3)
    for ax in (a1, a2):
        ax.grid(axis="y", visible=False)
    fig.tight_layout()
    return plots.save(fig, path)


def skill_chart(skill: pd.DataFrame, path: Path) -> Path:
    """Per crop: the model's gain over the last price, with its 95% bootstrap interval."""
    plots.style()
    t = skill.assign(crop=[_crop_label(c, v) for c, v in zip(skill["commodity"],
                                                               skill["variety"], strict=True)])
    order = t[t["h"] == 7].sort_values("skill")["crop"].tolist()
    y = {c: i for i, c in enumerate(order)}
    fig, axes = plt.subplots(1, 2, figsize=(10, 9), sharey=True, sharex=True)
    for ax, h, color in ((axes[0], 1, BLUE), (axes[1], 7, ORANGE)):
        d = t[t["h"] == h]
        rows = np.array([y[c] for c in d["crop"]])
        ax.axvline(0, color=plots.TEXT2, lw=1)
        ax.hlines(rows, 100 * d["skill_lo"], 100 * d["skill_hi"], color=color, lw=2)
        ok = (d["skill_lo"] > 0).to_numpy()
        ax.scatter(100 * d["skill"][ok], rows[ok], s=36, color=color, zorder=3,
                   edgecolor=plots.SURFACE, linewidth=1.5)
        ax.scatter(100 * d["skill"][~ok], rows[~ok], s=36, facecolor=plots.SURFACE, zorder=3,
                   edgecolor=color, linewidth=1.5)
        ax.set_title(f"{h} market day{'s' if h > 1 else ''} ahead")
        ax.set_xlabel("% smaller average error than the last price")
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(range(len(order)), order)
    axes[0].scatter([], [], s=36, color=plots.TEXT2, label="reliable gain (interval above 0)")
    axes[0].scatter([], [], s=36, facecolor=plots.SURFACE, edgecolor=plots.TEXT2,
                    linewidth=1.5, label="no reliable gain")
    axes[0].plot([], [], color=plots.TEXT2, lw=2, label="95% interval")
    axes[0].legend(loc="lower left", bbox_to_anchor=(0, -0.13), ncol=3)
    fig.suptitle("Model vs last price, 2025-26, with 95% intervals", x=0.07, ha="left",
                 fontsize=12, fontweight="bold")
    fig.tight_layout()
    return plots.save(fig, path)
