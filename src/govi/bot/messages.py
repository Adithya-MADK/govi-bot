"""Turn a forecast into words a farmer understands. All wording is in config/bot_text.yaml."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from govi.bot.names import crop_of, kind_key

LANGUAGES = ("si", "ta", "en")
LANGUAGE_NAMES = {"si": "සිංහල", "ta": "தமிழ்", "en": "English"}  # each in its own script
# A forecast this far from the latest price is called "up" or "down", otherwise "about the same"
TREND_THRESHOLD = 0.03


@dataclass(frozen=True)
class Outlook:
    h: int                  # market days ahead: 1 or 7
    date: dt.date
    point: float
    lo50: float
    hi50: float
    lo90: float
    hi90: float
    stable: bool            # the bot's policy says: expect the last price


@dataclass(frozen=True)
class Answer:
    commodity: str
    variety: str
    market: str
    last_price: float | None
    last_date: dt.date | None
    outlooks: tuple[Outlook, ...] = ()   # empty: no recent price to forecast from
    model_old: bool = False


def trend(point: float, last: float) -> str:
    change = point / last - 1
    if change >= TREND_THRESHOLD:
        return "up"
    if change <= -TREND_THRESHOLD:
        return "down"
    return "same"


class Texts:
    def __init__(self, data: dict):
        self.data = data

    def msg(self, key: str, lang: str, **values) -> str:
        return self.data["messages"][key][lang].format(**values)

    def crop(self, crop: str, lang: str) -> str:
        return self.data["crops"].get(crop, {}).get(lang, crop)

    def kind(self, kind: str, lang: str) -> str:
        return self.data["types"].get(kind, {}).get(lang, kind.strip("|"))

    def market(self, market: str, lang: str) -> str:
        return self.data["markets"].get(market, {}).get(lang, market)

    def label(self, commodity: str, variety: str, lang: str) -> str:
        """Crop name, with the kind in brackets where a crop has several."""
        name = self.crop(crop_of(commodity), lang)
        kind = kind_key(commodity, variety)
        return f"{name} ({self.kind(kind, lang)})" if kind in self.data["types"] else name

    def date(self, d: dt.date, lang: str) -> str:
        return self.data["date_format"][lang].format(
            weekday=self.data["weekdays"][lang][d.weekday()], day=d.day,
            month=self.data["months"][lang][d.month - 1])


def money(x: float) -> str:
    return f"{x:,.0f}"


def format_answer(a: Answer, lang: str, texts: Texts, made_on: dt.date | None = None) -> str:
    """made_on: the forecasts' date, given only when it is before today (the daily job failed)."""
    t = texts
    title = t.msg("title", lang, crop=t.label(a.commodity, a.variety, lang),
                  market=t.market(a.market, lang))
    if not a.outlooks:
        lines = [title, "", t.msg("no_recent_price", lang)]
        if a.last_price is not None:
            lines.append(t.msg("last_known_price", lang, price=money(a.last_price),
                               date=t.date(a.last_date, lang)))
        return "\n".join(lines)
    lines = [title, "", t.msg("latest_price", lang, price=money(a.last_price),
                              date=t.date(a.last_date, lang))]
    for o in a.outlooks:
        verdict = "stable" if o.stable else f"trend_{trend(o.point, a.last_price)}"
        lines += [
            "",
            t.msg("next_day" if o.h == 1 else "next_week", lang, date=t.date(o.date, lang)),
            t.msg("most_likely", lang, price=money(o.point)),
            t.msg("likely_between", lang, low=money(o.lo50), high=money(o.hi50)),
            t.msg("almost_surely", lang, low=money(o.lo90), high=money(o.hi90)),
            t.msg(verdict, lang),
        ]
    lines += ["", t.msg("disclaimer", lang)]
    if made_on is not None:
        lines.append(t.msg("old_forecast", lang, date=t.date(made_on, lang)))
    if a.model_old:
        lines.append(t.msg("old_model", lang))
    return "\n".join(lines)
