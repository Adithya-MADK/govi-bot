"""fetch_daily: only listed bulletins in the date window that are not stored yet."""

import datetime as dt
from pathlib import Path

import pytest

from govi.harti import update
from govi.harti.fetch import Refused
from govi.harti.listing import Bulletin

D = dt.date


class FakeClient:
    def get(self, url):
        class R:
            text = "listing"

            def raise_for_status(self):
                pass
        return R()


@pytest.fixture
def fake(monkeypatch):
    listed = [Bulletin(f"https://x/{d}.pdf", D(2026, 12, d), D(2026, 12, d)) for d in range(1, 15)]
    listed.append(Bulletin("https://x/undated.pdf", None, None))
    calls = []
    monkeypatch.setattr(update, "parse_daily_listing", lambda text: listed)
    monkeypatch.setattr(update, "stored_urls", lambda s: {"https://x/12.pdf"})

    def download(b, client, folder):
        calls.append(b.start.day)
        return "ok", Path(f"{b.start.day}.pdf")
    monkeypatch.setattr(update, "download", download)
    monkeypatch.setattr(update, "ingest_daily", lambda s, b, path: "ok")
    return calls


def test_only_new_bulletins_in_the_window(fake):
    counts = update.fetch_daily(None, FakeClient(), D(2026, 12, 10), D(2026, 12, 14))
    assert fake == [10, 11, 13, 14]          # 12 is stored; 1-9 are outside the window
    assert counts == {"ok": 4}


def test_reparse_includes_stored(fake):
    update.fetch_daily(None, FakeClient(), D(2026, 12, 12), D(2026, 12, 12), reparse=True)
    assert fake == [12]


def test_stops_after_repeated_fetch_errors(monkeypatch, fake):
    monkeypatch.setattr(update, "download", lambda b, c, f: ("fetch_error", None))
    stopped = []
    counts = update.fetch_daily(None, FakeClient(), D(2026, 12, 1), D(2026, 12, 14),
                                on_stop=stopped.append)
    assert counts == {"fetch_error": update.MAX_CONSECUTIVE_ERRORS} and stopped


def test_refusal_propagates(monkeypatch, fake):
    def refuse(b, c, f):
        raise Refused("429")
    monkeypatch.setattr(update, "download", refuse)
    with pytest.raises(Refused):
        update.fetch_daily(None, FakeClient(), D(2026, 12, 1), D(2026, 12, 14))
