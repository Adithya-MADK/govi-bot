"""Write forecasts to the predictions table (upsert, in chunks)."""

from __future__ import annotations

import pandas as pd
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from govi.forecast.policy import BAND_COLS
from govi.models import Prediction

CHUNK = 2_000  # rows per statement: Postgres allows at most 65,535 parameters
UPDATE = ["model_version", "cutoff_date", "target_date", "last_price", "point", *BAND_COLS,
          "confidence", "actual"]


def id_maps(s: Session) -> tuple[dict[str, int], dict[str, int]]:
    com = dict(s.execute(text("select canonical_name, id from commodities")).all())
    mkt = dict(s.execute(text("select name, id from markets")).all())
    return com, mkt


def to_rows(preds: pd.DataFrame, s: Session, run_id: str, run_kind: str,
            model_version: str | None, lag_days: int) -> list[dict]:
    """preds: KEY columns + p0, y, point, lo/hi bands, method, optional cutoff and confidence."""
    com, mkt = id_maps(s)
    missing = (set(preds["commodity"]) - com.keys()) | (set(preds["market"]) - mkt.keys())
    if missing:
        raise ValueError(f"names not in the database: {sorted(missing)}")
    cutoff = preds["cutoff"] if "cutoff" in preds else \
        preds["issue_date"] - pd.Timedelta(days=lag_days)
    conf = preds["confidence"] if "confidence" in preds else pd.Series(None, index=preds.index)
    d = pd.DataFrame({
        "run_id": run_id, "run_kind": run_kind, "model_version": model_version,
        "method": preds["method"].to_numpy(),
        "issue_date": pd.to_datetime(preds["issue_date"]).dt.date.to_numpy(),
        "cutoff_date": pd.to_datetime(cutoff).dt.date.to_numpy(),
        "target_date": pd.to_datetime(preds["target_date"]).dt.date.to_numpy(),
        "horizon": preds["h"].astype(int).to_numpy(),
        "commodity_id": preds["commodity"].map(com).to_numpy(),
        "variety": preds["variety"].to_numpy(),
        "market_id": preds["market"].map(mkt).to_numpy(),
        "last_price": preds["p0"].astype(float).to_numpy(),
        "point": preds["point"].astype(float).to_numpy(),
        **{c: preds[c].astype(float).to_numpy() for c in BAND_COLS},
        "confidence": conf.to_numpy(),
        "actual": preds["y"].astype(float).to_numpy(),
    })
    d = d.astype(object).where(d.notna(), None)
    for c in ("horizon", "commodity_id", "market_id"):
        d[c] = d[c].astype(int)
    return d.to_dict("records")


def store(s: Session, preds: pd.DataFrame, run_id: str, run_kind: str,
          model_version: str | None, lag_days: int) -> int:
    rows = to_rows(preds, s, run_id, run_kind, model_version, lag_days)
    for i in range(0, len(rows), CHUNK):
        stmt = insert(Prediction).values(rows[i:i + CHUNK])
        s.execute(stmt.on_conflict_do_update(
            constraint="uq_predictions_row",
            set_={k: getattr(stmt.excluded, k) for k in UPDATE}))
    s.commit()
    return len(rows)

