"""Compute the day's forecasts for the bot (`govi forecast-all`): the same code as `govi predict`,
for every modelled series at once, saved to a file the bot reads.

Only the last HISTORY_DAYS of prices and weather are loaded. The longest feature window is 365 days
(plus a few observations of lags and 60 days of rainfall lags), so the forecasts are identical to
using all history, at a fraction of the memory.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from govi.bot.messages import Answer, Outlook
from govi.bot.snapshot import FORECASTS_FILE, Snapshot
from govi.config import ROOT
from govi.forecast import live
from govi.forecast.data import SERIES
from govi.forecast.policy import MODEL_CONFIDENCE

log = logging.getLogger("govi.bot")
MODELS_DIR = ROOT / "models"
HISTORY_DAYS = 800


def load_recent(since: dt.date) -> tuple[pd.DataFrame, pd.DataFrame]:
    from govi.db import get_session
    from govi.forecast.data import load_panel, load_weather
    with get_session() as s:
        return load_panel(s, since=since), load_weather(s, since=since)


def build_snapshot(saved: live.Saved, panel: pd.DataFrame, weather: pd.DataFrame,
                   today: dt.date) -> Snapshot:
    issue = pd.Timestamp(today)
    cutoff = issue - pd.Timedelta(days=saved.manifest["lag_days"])
    series = list(saved.series[SERIES].itertuples(index=False, name=None))
    f = live.forecast(saved, panel, weather, issue, saved.series[SERIES])
    old = (issue - saved.until).days > live.STALE_DAYS

    known = panel[panel["date"] <= cutoff].sort_values("date").groupby(SERIES).tail(1)
    last = {(r.commodity, r.variety, r.market): (float(r.mid), r.date.date())
            for r in known.itertuples()}
    answers = {k: Answer(*k, *last.get(k, (None, None)), model_old=old) for k in series}

    if not f.empty:
        for k, g in f.groupby(SERIES, sort=False):
            outlooks = tuple(
                Outlook(int(r.h), r.target_date.date(), float(r.point), float(r.lo50),
                        float(r.hi50), float(r.lo90), float(r.hi90),
                        stable=r.confidence != MODEL_CONFIDENCE)
                for r in g.sort_values("h").itertuples())
            r0 = g.iloc[0]
            answers[k] = Answer(*k, float(r0["p0"]), r0["info_date"].date(), outlooks, old)
    return Snapshot(series, answers, today, saved.manifest["version"],
                    datetime.now(UTC).isoformat(timespec="seconds"))


def write_forecasts(today: dt.date, models_dir: Path = MODELS_DIR,
                    path: Path = FORECASTS_FILE) -> Snapshot:
    """Forecasts issued on `today` (prices up to today - lag), saved for the bot."""
    started = time.monotonic()
    saved = live.load(None, models_dir)
    panel, weather = load_recent(today - dt.timedelta(days=HISTORY_DAYS))
    snap = build_snapshot(saved, panel, weather, today)
    snap.save(path)
    log.info("forecasts for %s (model %s, prices to %s): %d of %d series in %.0f s",
             today, snap.model_version, panel["date"].max().date(), len(snap.fresh),
             len(snap.series), time.monotonic() - started)
    return snap
