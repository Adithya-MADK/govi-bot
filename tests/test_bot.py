"""Bot replies, the forecasts file, storage and token safety. No network and no database."""

import asyncio
import datetime as dt
import json
import logging
import string
import subprocess
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

from govi.bot import service, snapshot
from govi.bot.app import GoviBot, RedactingFormatter
from govi.bot.messages import LANGUAGES, Answer, Outlook, Texts, format_answer, trend
from govi.bot.names import load_yaml
from govi.bot.storage import Storage
from govi.forecast.policy import LOW_CONFIDENCE, MODEL_CONFIDENCE

TEXTS = Texts(load_yaml("bot_text.yaml"))
TODAY = dt.date(2026, 12, 18)


def outlook(h=1, point=660.0, stable=False):
    return Outlook(h, TODAY + dt.timedelta(days=h), point, 640, 680, 560, 1750, stable)


def answer(*outlooks, **kw):
    kw.setdefault("last_price", 600.0)
    kw.setdefault("last_date", TODAY - dt.timedelta(days=2))
    return Answer("Carrot", "", "Dambulla", outlooks=outlooks, **kw)


def test_trend_has_a_dead_band():
    assert [trend(p, 100) for p in (103, 102.9, 100, 97.1, 97)] == \
        ["up", "same", "same", "same", "down"]


@pytest.mark.parametrize("lang", LANGUAGES)
def test_answer_shows_both_horizons_in_plain_words(lang):
    text = format_answer(answer(outlook(1), outlook(7, 500)), lang, TEXTS)
    assert "%" not in text
    for piece in ("600", "660", "500", "640", "680", "560", "1,750",
                  TEXTS.crop("Carrot", lang), TEXTS.market("Dambulla", lang),
                  TEXTS.date(TODAY + dt.timedelta(days=7), lang),
                  TEXTS.msg("trend_up", lang), TEXTS.msg("trend_down", lang),
                  TEXTS.msg("disclaimer", lang)):
        assert piece in text
    assert TEXTS.msg("old_model", lang) not in text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_stable_replaces_the_up_down_line(lang):
    # a point 10% up would say "up", but a stable forecast never does
    text = format_answer(answer(outlook(1, stable=True), outlook(7)), lang, TEXTS)
    assert text.count(TEXTS.msg("stable", lang)) == 1
    assert text.count(TEXTS.msg("trend_up", lang)) == 1


def test_no_recent_price_and_old_model():
    text = format_answer(answer(), "en", TEXTS)
    assert TEXTS.msg("no_recent_price", "en") in text and "600" in text
    assert "Most likely" not in text
    never = format_answer(answer(last_price=None, last_date=None), "en", TEXTS)
    assert "Last price" not in never
    old = format_answer(answer(outlook(), model_old=True), "en", TEXTS)
    assert TEXTS.msg("old_model", "en") in old


def test_kind_is_named_in_the_title():
    assert TEXTS.label("Potato (Local)", "N'Eliya", "en") == "Potato (Nuwara Eliya)"
    assert TEXTS.label("Carrot", "", "en") == "Carrot"


def test_every_message_exists_in_every_language_with_the_same_placeholders():
    fields = lambda s: {f for _, f, _, _ in string.Formatter().parse(s) if f}  # noqa: E731
    for key, m in TEXTS.data["messages"].items():
        assert set(m) == set(LANGUAGES), key
        assert len({frozenset(fields(m[x])) for x in LANGUAGES}) == 1, key
    for part in ("crops", "types", "markets"):
        assert all(set(v) == set(LANGUAGES) for v in TEXTS.data[part].values()), part


def fake_saved(until="2026-12-15"):
    series = pd.DataFrame({"commodity": ["Carrot", "Lime", "Lime"], "variety": ["", "", ""],
                           "market": ["Dambulla", "Dambulla", "Kandy"]})
    return SimpleNamespace(series=series, manifest={"lag_days": 1, "version": "v1"},
                           until=pd.Timestamp(until))


def fake_forecast(saved, panel, weather, issue, series):
    return pd.DataFrame([
        {"commodity": c, "variety": "", "market": "Dambulla", "h": h,
         "target_date": issue + pd.Timedelta(days=h), "info_date": issue - pd.Timedelta(days=2),
         "p0": 600.0, "point": 660.0, "lo50": 640.0, "hi50": 680.0, "lo90": 560.0, "hi90": 750.0,
         "confidence": MODEL_CONFIDENCE if c == "Carrot" else LOW_CONFIDENCE}
        for c in ("Carrot", "Lime") for h in (7, 1)])


PANEL = pd.DataFrame({"date": pd.to_datetime(["2026-12-16", "2026-11-01"]),
                      "market": ["Dambulla", "Kandy"], "commodity": ["Carrot", "Lime"],
                      "variety": ["", ""], "mid": [600.0, 300.0]})


def test_snapshot_marks_stable_and_keeps_the_last_price_where_data_is_old(monkeypatch):
    monkeypatch.setattr(service.live, "forecast", fake_forecast)
    snap = service.build_snapshot(fake_saved(), PANEL, None, TODAY)
    carrot = snap.answers[("Carrot", "", "Dambulla")]
    assert [o.h for o in carrot.outlooks] == [1, 7] and not carrot.outlooks[0].stable
    assert snap.answers[("Lime", "", "Dambulla")].outlooks[0].stable
    old = snap.answers[("Lime", "", "Kandy")]
    assert not old.outlooks and old.last_price == 300.0 and old.last_date == dt.date(2026, 11, 1)
    # Kandy's lime price is old: kept for a typed answer, but no button
    assert snap.markets("Lime|") == ["Dambulla"] and snap.markets() == ["Dambulla"]
    assert snap.crops_at("Kandy") == [] and "Lime" in snap.crops()
    assert not carrot.model_old
    assert service.build_snapshot(fake_saved("2026-11-30"), PANEL, None, TODAY) \
        .answers[("Carrot", "", "Dambulla")].model_old


def test_markets_are_ordered_by_importance():
    markets = ["Bandarawela", "Kandy", "Nuwara Eliya", "Keppetipola", "Meegoda", "Peliyagoda",
               "Dambulla", "Veyangoda"]
    assert sorted(markets, key=snapshot.market_rank) == [
        "Dambulla", "Peliyagoda", "Meegoda", "Keppetipola", "Nuwara Eliya", "Bandarawela",
        "Kandy", "Veyangoda"]


def test_forecasts_file_round_trip_and_reload(monkeypatch, tmp_path):
    monkeypatch.setattr(service.live, "forecast", fake_forecast)
    snap = service.build_snapshot(fake_saved(), PANEL, None, TODAY)
    path = tmp_path / "forecasts.json"
    snap.save(path)
    f = snapshot.SnapshotFile(path)
    back = f.snapshot()
    assert back.answers == snap.answers and back.series == snap.series
    assert (back.issue_date, back.model_version) == (TODAY, "v1")
    assert f.snapshot() is back                      # unchanged file: not read again
    snapshot.Snapshot(snap.series[:1], {snap.series[0]: snap.answers[snap.series[0]]},
                      TODAY + dt.timedelta(days=1), "v2").save(path)
    assert f.snapshot().model_version == "v2"
    with pytest.raises(FileNotFoundError):
        snapshot.SnapshotFile(tmp_path / "missing.json").snapshot()


def test_old_forecasts_say_when_they_were_made():
    made = TODAY - dt.timedelta(days=3)
    text = format_answer(answer(outlook()), "en", TEXTS, made_on=made)
    assert TEXTS.msg("old_forecast", "en", date=TEXTS.date(made, "en")) in text
    assert "made on" not in format_answer(answer(outlook()), "en", TEXTS)


def test_the_bot_does_not_load_pandas_or_lightgbm():
    code = ("import sys, govi.bot.app; "
            "print(sorted(m for m in ('pandas', 'lightgbm', 'sqlalchemy') if m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_storage_keeps_no_user_id(tmp_path):
    s = Storage(tmp_path)
    s.set_language(987654321, "ta")
    s.log_usage("ta", "answered", crop="Carrot", kind="Carrot|", market="Dambulla")
    assert Storage(tmp_path).language(987654321) == "ta" and Storage(tmp_path).language(1) is None
    for f in tmp_path.iterdir():
        assert "987654321" not in f.read_text(encoding="utf-8")
    row = json.loads((tmp_path / "usage.jsonl").read_text(encoding="utf-8"))
    assert set(row) == {"time", "crop", "type", "market", "language", "outcome"}


def test_token_is_blanked_in_messages_and_tracebacks():
    f = RedactingFormatter(None, "123:SECRET")
    try:
        raise ValueError("https://api.telegram.org/bot123:SECRET/getMe failed")
    except ValueError as e:
        record = logging.LogRecord("x", logging.ERROR, "", 0, "token %s", ("123:SECRET",),
                                   (type(e), e, e.__traceback__))
    out = f.format(record)
    assert "SECRET" not in out and "<token>" in out


class Chat:
    def __init__(self, tmp_path, snapshot):
        self.sent = []
        self.bot = GoviBot(SimpleNamespace(snapshot=lambda: snapshot), Storage(tmp_path))

    def update(self, text=None, data=None):
        async def send(t, reply_markup=None):
            buttons = [b.callback_data for row in reply_markup.inline_keyboard for b in row] \
                if reply_markup else []
            self.sent.append((t, buttons))

        async def ack():
            pass

        return SimpleNamespace(
            effective_user=SimpleNamespace(id=5),
            effective_chat=SimpleNamespace(send_message=send),
            effective_message=SimpleNamespace(text=text),
            callback_query=SimpleNamespace(data=data, answer=ack))

    def say(self, text):
        asyncio.run(self.bot.text(self.update(text=text), None))
        return self.sent[-1]

    def tap(self, data):
        asyncio.run(self.bot.button(self.update(data=data), None))
        return self.sent[-1]


def test_conversation_from_language_to_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(service.live, "forecast", fake_forecast)
    chat = Chat(tmp_path, service.build_snapshot(fake_saved(), PANEL, None, TODAY))
    asyncio.run(chat.bot.start(chat.update(), None))
    assert chat.sent[-1][1] == ["lang:si", "lang:ta", "lang:en"]
    assert chat.tap("lang:si")[0] == TEXTS.msg("welcome", "si")
    # typed in Singlish, answered in the chosen language
    text, buttons = chat.say("karat mila keeyada")
    assert text == TEXTS.msg("choose_market", "si", crop="කැරට්")
    assert buttons == ["q:Carrot||Dambulla"]
    assert TEXTS.msg("trend_up", "si") in chat.tap(buttons[0])[0]
    assert chat.say("leeks")[0] == TEXTS.msg("not_modelled", "si")   # not in this model
    assert chat.say("qzxwv")[0] == TEXTS.msg("unknown_crop", "si")
    assert chat.say("kolikuttu") == (TEXTS.msg("only_sour_banana", "si"),
                                     ["crop:Banana (Sour)"])
    # /markets path: market, then crop
    assert chat.tap("at:Dambulla")[1] == ["in:Dambulla|Carrot", "in:Dambulla|Lime"]
    assert TEXTS.msg("stable", "si") in chat.tap("in:Dambulla|Lime")[0]
