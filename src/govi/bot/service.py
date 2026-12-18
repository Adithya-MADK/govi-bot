"""Forecasts for the bot: the same code as `govi predict`, computed once for every modelled series
and cached.

The cache is rebuilt when the day, the model or the newest price date changes. The last two are
looked at no more than every RECHECK_SECONDS. While a rebuild runs, questions are answered from the
previous snapshot if it is from today.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from govi.bot.messages import Answer, Outlook
from govi.bot.names import crop_of, kind_key
from govi.config import ROOT
from govi.forecast import live
from govi.forecast.data import SERIES
from govi.forecast.policy import MODEL_CONFIDENCE

log = logging.getLogger("govi.bot")
MODELS_DIR = ROOT / "models"
RECHECK_SECONDS = 600
# Market buttons come in this order, then the rest alphabetically
MARKET_ORDER = ["Dambulla", "Peliyagoda", "Meegoda", "Keppetipola", "Nuwara Eliya"]


def market_rank(market: str) -> tuple[int, str]:
    return (MARKET_ORDER.index(market) if market in MARKET_ORDER else len(MARKET_ORDER), market)


def newest_price_date() -> dt.date | None:
    from govi.db import get_session
    with get_session() as s:
        return s.execute(text("select max(period_start) from range_prices "
                              "where source = 'harti_daily'")).scalar()


def load_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    from govi.db import get_session
    from govi.forecast.data import load_panel, load_weather
    with get_session() as s:
        return load_panel(s), load_weather(s)


@dataclass
class Snapshot:
    """Everything needed to answer today's questions."""

    series: list[tuple[str, str, str]]               # modelled (commodity, variety, market)
    answers: dict[tuple[str, str, str], Answer]

    @property
    def fresh(self) -> list[tuple[str, str, str]]:
        """Series with a price in the last 14 days: the only ones offered as buttons."""
        return [k for k in self.series if self.answers[k].outlooks]

    def crops(self) -> list[str]:
        """Every modelled crop, fresh or not."""
        return sorted({crop_of(c) for c, _, _ in self.series})

    def kinds(self, crop: str, market: str | None = None) -> list[str]:
        return sorted({kind_key(c, v) for c, v, m in self.fresh
                       if crop_of(c) == crop and market in (None, m)})

    def markets(self, kind: str | None = None) -> list[str]:
        return sorted({m for c, v, m in self.fresh if kind in (None, kind_key(c, v))},
                      key=market_rank)

    def crops_at(self, market: str) -> list[str]:
        return sorted({crop_of(c) for c, _, m in self.fresh if m == market})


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
    return Snapshot(series, answers)


class ForecastService:
    def __init__(self, models_dir: Path = MODELS_DIR, today: Callable[[], dt.date] = dt.date.today,
                 clock: Callable[[], float] = time.monotonic,
                 newest: Callable[[], dt.date | None] = newest_price_date,
                 data: Callable[[], tuple[pd.DataFrame, pd.DataFrame]] = load_data):
        self.models_dir = Path(models_dir)
        self._today, self._clock, self._newest, self._data = today, clock, newest, data
        self._lock = threading.Lock()
        self._snapshot: Snapshot | None = None
        self._key: tuple | None = None
        self._checked = 0.0

    def snapshot(self) -> Snapshot:
        current, key = self._snapshot, self._key
        if self._lock.locked() and current and key[0] == self._today():
            return current
        with self._lock:
            today, now = self._today(), self._clock()
            if (self._snapshot and self._key[0] == today
                    and now - self._checked < RECHECK_SECONDS):
                return self._snapshot
            version = (self.models_dir / "LATEST").read_text(encoding="utf-8").strip()
            key = (today, version, self._newest())
            if key != self._key:
                started = time.monotonic()
                saved = live.load(version, self.models_dir)
                self._snapshot = build_snapshot(saved, *self._data(), today)
                self._key = key
                log.info("forecasts ready for %s (model %s, prices to %s) in %.1f s",
                         today, version, key[2], time.monotonic() - started)
            self._checked = now
            return self._snapshot
