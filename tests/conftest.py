import datetime as dt
from functools import cache
from pathlib import Path

import pytest

from govi.cbsl.parsers.detect import parse_report

FIX = Path(__file__).parent / "fixtures" / "cbsl"


@cache
def _parse(name: str, date: str):
    return parse_report(FIX / name, dt.date.fromisoformat(date))


@pytest.fixture
def parsed():
    return _parse


def find(rep, commodity, market, price_type):
    hits = [p for p in rep.prices
            if p.commodity == commodity and p.market == market and p.price_type == price_type]
    assert len(hits) <= 1, hits
    return hits[0] if hits else None
