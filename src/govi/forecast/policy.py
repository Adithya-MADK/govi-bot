"""Which method the bot uses per crop and horizon, chosen on the 2022-24 dev period only.

The rule, from the dev skill table (results.skill_table on the dev backtest):
- point: the model where its gain over naive is reliable on dev (skill CI above 0); otherwise the
  last known price. Those crops are flagged "stable / low model confidence".
- range: the model's calibrated range where its 90% interval score on dev beats the
  history-spread range; otherwise the last price's own calibrated range (naive_conformal: the
  same weekly conformal step as the model's, on the last price's recent errors). Always the
  latter when the point is the last price.

Choosing on dev keeps the 2025-26 test period untouched: the test only measures the choice.
`apply_policy` turns a backtest's predictions into the method the bot would actually have used,
named "govi".
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from govi.forecast.intervals import LEVELS

CROP = ["commodity", "variety"]
POLICY_METHOD = "govi"
MODEL_CONFIDENCE = "model"
LOW_CONFIDENCE = "stable / low model confidence"
NOT_MODELLED = "not modelled / low confidence"
BAND_COLS = [f"{s}{c}" for c in LEVELS for s in ("lo", "hi")]
FALLBACK_RANGE = "naive_conformal"


def choose_policy(dev_skill: pd.DataFrame) -> pd.DataFrame:
    """One row per crop and horizon: point ('model'|'naive'), range ('model'|'naive_conformal'),
    confidence label, and the dev numbers behind the choice."""
    t = dev_skill.copy()
    t["variety"] = t["variety"].fillna("")
    use_model = t["verdict"].isin(["clear gain", "small gain"]).to_numpy()
    better_range = (t["interval_score_pct90_model"] <= t["interval_score_pct90_spread"]).to_numpy()
    t["point"] = np.where(use_model, "model", "naive")
    t["range"] = np.where(use_model & better_range, "model", FALLBACK_RANGE)
    t["confidence"] = np.where(use_model, MODEL_CONFIDENCE, LOW_CONFIDENCE)
    return t[[*CROP, "h", "point", "range", "confidence", "verdict", "skill", "skill_lo",
              "interval_score_pct90_model", "interval_score_pct90_spread"]].rename(
        columns={"verdict": "dev_verdict", "skill": "dev_skill", "skill_lo": "dev_skill_lo",
                 "interval_score_pct90_model": "dev_is90_model",
                 "interval_score_pct90_spread": "dev_is90_spread"})


def lookup(policy: pd.DataFrame, commodity: str, variety: str, h: int) -> dict:
    """The policy row for one crop and horizon; crops without one are not modelled."""
    r = policy[(policy["commodity"] == commodity) & (policy["variety"] == variety)
               & (policy["h"] == h)]
    if r.empty:
        return {"point": "naive", "range": FALLBACK_RANGE, "confidence": NOT_MODELLED}
    return r.iloc[0].to_dict()


def apply_policy(preds: pd.DataFrame, policy: pd.DataFrame, model: str = "lgbm") -> pd.DataFrame:
    """Rows of method "govi": per crop and horizon, the point and range the policy picks from the
    model, naive and naive_conformal predictions of the same backtest."""
    key = [*CROP, "market", "issue_date", "h", "target_date"]
    pick = {m: preds[preds["method"] == m].set_index(key)
            for m in (model, "naive", FALLBACK_RANGE)}
    base = pick[model][["p0", "y", "fold"]].copy()
    pol = policy.set_index([*CROP, "h"])
    idx = pd.MultiIndex.from_arrays([base.index.get_level_values(k) for k in [*CROP, "h"]])
    p = pol.reindex(idx)
    point_src = p["point"].fillna("naive").to_numpy()
    range_src = p["range"].fillna(FALLBACK_RANGE).to_numpy()
    base["point"] = np.where(point_src == "model",
                             pick[model]["point"].to_numpy(),
                             pick["naive"]["point"].reindex(base.index).to_numpy())
    for c in BAND_COLS:
        base[c] = np.where(range_src == "model", pick[model][c].to_numpy(),
                           pick[FALLBACK_RANGE][c].reindex(base.index).to_numpy())
    base["confidence"] = p["confidence"].fillna(NOT_MODELLED).to_numpy()
    return base.reset_index().assign(method=POLICY_METHOD)


def verdict_changes(dev_skill: pd.DataFrame, test_skill: pd.DataFrame) -> pd.DataFrame:
    """Dev and test verdicts side by side, with a flag where the gain/no-gain call flips."""
    cols = [*CROP, "h", "skill", "skill_lo", "skill_hi", "verdict"]
    d = dev_skill[cols].assign(variety=lambda x: x["variety"].fillna(""))
    t = test_skill[cols].assign(variety=lambda x: x["variety"].fillna(""))
    j = d.merge(t, on=[*CROP, "h"], how="outer", suffixes=("_dev", "_test"))
    gain = lambda v: v.isin(["clear gain", "small gain"])  # noqa: E731
    j["model_used"] = gain(j["verdict_dev"])
    j["flips"] = gain(j["verdict_dev"]) != gain(j["verdict_test"])
    j["any_change"] = j["verdict_dev"] != j["verdict_test"]
    return j.sort_values(["h", "flips", "commodity"], ascending=[True, False, True])
