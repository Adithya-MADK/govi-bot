"""Turn backtest predictions into the tables used in the results write-up.

Skill = 1 - MAE(model) / MAE(naive): the share of the naive forecast's error the model removes
(0 = no better than "same as the last price", 0.2 = 20% smaller errors, negative = worse).
Its 95% confidence interval comes from a block bootstrap over calendar months: whole months are
resampled, so a few unusual weeks cannot make a crop look predictable by luck.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from govi.forecast.metrics import summarize

CROP = ["commodity", "variety"]
N_BOOT = 1000
CLEAR_GAIN = 0.05  # lower end of the skill CI needed to call the gain "clear"


def _boot_skill(g: pd.DataFrame, rng: np.random.Generator) -> tuple[float, float, float]:
    """g: one row per month with columns ae_model, ae_naive (sums of absolute errors)."""
    m, n = g["ae_model"].to_numpy(), g["ae_naive"].to_numpy()
    idx = rng.integers(0, len(g), size=(N_BOOT, len(g)))
    boot = 1 - m[idx].sum(axis=1) / n[idx].sum(axis=1)
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return float(1 - m.sum() / n.sum()), float(lo), float(hi)


def skill_table(preds: pd.DataFrame, model: str = "lgbm", base: str = "naive",
                interval_base: str = "history_spread", seed: int = 0) -> pd.DataFrame:
    """Per crop and horizon: skill vs naive with CI, and the model's ranges vs the interval
    baseline's."""
    rng = np.random.default_rng(seed)
    key = [*CROP, "market", "issue_date", "h"]
    a = preds[preds["method"] == model].set_index(key)
    b = preds[preds["method"] == base].set_index(key)
    j = a[["y", "point"]].join(b[["point"]], rsuffix="_naive", how="inner").reset_index()
    j["ae_model"] = (j["y"] - j["point"]).abs()
    j["ae_naive"] = (j["y"] - j["point_naive"]).abs()
    j["month"] = j["issue_date"].dt.to_period("M")
    monthly = j.groupby([*CROP, "h", "month"])[["ae_model", "ae_naive"]].sum().reset_index()
    rows = []
    for (c, v, h), g in monthly.groupby([*CROP, "h"]):
        s, lo, hi = _boot_skill(g, rng)
        rows.append({"commodity": c, "variety": v, "h": h, "skill": s, "skill_lo": lo,
                     "skill_hi": hi})
    t = pd.DataFrame(rows)
    t["verdict"] = np.select([t["skill_lo"] >= CLEAR_GAIN, t["skill_lo"] > 0],
                             ["clear gain", "small gain"], "no reliable gain")
    m = summarize(preds[preds["method"].isin([model, base, interval_base])],
                  [*CROP, "h", "method"]).set_index([*CROP, "h", "method"])
    for col in [c for c in ("mape", "coverage50", "coverage80", "coverage90", "width_pct90",
                             "interval_score_pct90") if c in m.columns]:
        t[f"{col}_model"] = [m.loc[(r.commodity, r.variety, r.h, model), col]
                             for r in t.itertuples()]
    t["mape_naive"] = [m.loc[(r.commodity, r.variety, r.h, base), "mape"] for r in t.itertuples()]
    for col in ("coverage90", "width_pct90", "interval_score_pct90"):
        t[f"{col}_spread"] = [m.loc[(r.commodity, r.variety, r.h, interval_base), col]
                              for r in t.itertuples()]
    return t.sort_values(["h", "skill"], ascending=[True, False]).reset_index(drop=True)


def ablation_table(preds: pd.DataFrame, model: str = "lgbm") -> pd.DataFrame:
    """MAPE and 90% interval score of the full model and of the model without each group,
    with the change caused by dropping the group (positive = the group helps)."""
    s = summarize(preds[preds["method"].str.startswith(model)], ["h", "method"])
    full = s[s["method"] == model].set_index("h")
    s["mape_increase_without"] = s["mape"] - s["h"].map(full["mape"])
    s["interval_score_increase_without"] = (s["interval_score_pct90"]
                                            - s["h"].map(full["interval_score_pct90"]))
    s["dropped"] = s["method"].str.replace(f"{model}-no-", "", regex=False) \
        .replace({model: "(nothing: full model)"})
    return s[["h", "dropped", "mape", "mape_increase_without", "interval_score_pct90",
              "interval_score_increase_without", "coverage90"]]
