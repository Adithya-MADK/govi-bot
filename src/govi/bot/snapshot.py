"""The day's forecasts as the bot sees them, saved to and read from a JSON file.

`govi forecast-all` (the daily job) writes the file; the bot only reads it. This module must not
import pandas, LightGBM or the database, so that the bot process stays small.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

from govi.bot.messages import Answer, Outlook
from govi.bot.names import crop_of, kind_key
from govi.config import ROOT

FORECASTS_FILE = ROOT / "data" / "bot" / "forecasts.json"
# Market buttons come in this order, then the rest alphabetically
MARKET_ORDER = ["Dambulla", "Peliyagoda", "Meegoda", "Keppetipola", "Nuwara Eliya"]


def market_rank(market: str) -> tuple[int, str]:
    return (MARKET_ORDER.index(market) if market in MARKET_ORDER else len(MARKET_ORDER), market)


@dataclass
class Snapshot:
    """Everything needed to answer questions on and after issue_date."""

    series: list[tuple[str, str, str]]               # modelled (commodity, variety, market)
    answers: dict[tuple[str, str, str], Answer]
    issue_date: dt.date | None = None
    model_version: str = ""
    made_at: str = field(default="")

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

    # JSON

    def to_json(self) -> str:
        def answer(a: Answer) -> dict:
            d = asdict(a)
            d["last_date"] = a.last_date.isoformat() if a.last_date else None
            for o in d["outlooks"]:
                o["date"] = o["date"].isoformat()
            return d
        return json.dumps({
            "issue_date": self.issue_date.isoformat() if self.issue_date else None,
            "model_version": self.model_version, "made_at": self.made_at,
            "answers": [answer(self.answers[k]) for k in self.series],
        }, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> Snapshot:
        d = json.loads(text)
        answers = {}
        for a in d["answers"]:
            outlooks = tuple(Outlook(**{**o, "date": dt.date.fromisoformat(o["date"])})
                             for o in a.pop("outlooks"))
            last = dt.date.fromisoformat(a["last_date"]) if a["last_date"] else None
            ans = Answer(**{**a, "last_date": last, "outlooks": outlooks})
            answers[(ans.commodity, ans.variety, ans.market)] = ans
        issue = dt.date.fromisoformat(d["issue_date"]) if d["issue_date"] else None
        return cls(list(answers), answers, issue, d["model_version"], d["made_at"])

    def save(self, path: Path = FORECASTS_FILE) -> None:
        """Write atomically, so the bot never reads half a file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(self.to_json(), encoding="utf-8")
        os.replace(tmp, path)


class SnapshotFile:
    """The bot's view of forecasts.json, read again whenever the file changes."""

    def __init__(self, path: Path = FORECASTS_FILE):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._snapshot: Snapshot | None = None
        self._stamp: tuple[int, int] | None = None

    def snapshot(self) -> Snapshot:
        with self._lock:
            st = self.path.stat()          # FileNotFoundError: forecast-all has not run yet
            stamp = (st.st_mtime_ns, st.st_size)
            if stamp != self._stamp:
                self._snapshot = Snapshot.from_json(self.path.read_text(encoding="utf-8"))
                self._stamp = stamp
            return self._snapshot
