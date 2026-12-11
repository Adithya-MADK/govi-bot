"""Name normalisation: raw names from reports/APIs -> canonical commodity / market."""

import re
from functools import lru_cache

import yaml

from govi.config import settings


def name_key(raw: str) -> str:
    """Lowercase, drop punctuation, fix CBSL's 'lmp' typo for 'Imp', collapse spaces."""
    s = raw.lower().replace("-", " ")
    s = re.sub(r"[()\[\].,:*]", " ", s)
    s = re.sub(r"\bimp(orted)?\b|\blmp\b", "imp", s)
    s = re.sub(r"\blocal\b", "local", s)
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(maxsize=1)
def _commodity_index() -> dict[str, dict]:
    data = yaml.safe_load((settings.config_dir / "commodities.yaml").read_text(encoding="utf-8"))
    idx: dict[str, dict] = {}
    for c in data["commodities"]:
        for n in [c["name"], *c.get("aliases", [])]:
            idx[name_key(n)] = c
    return idx


@lru_cache(maxsize=1)
def _market_index() -> dict[str, dict]:
    data = yaml.safe_load((settings.config_dir / "markets.yaml").read_text(encoding="utf-8"))
    idx: dict[str, dict] = {}
    for m in data["markets"]:
        for n in [m["name"], *m.get("aliases", [])]:
            idx[name_key(n)] = m
    return idx


def match_commodity(raw: str) -> dict | None:
    return _commodity_index().get(name_key(raw))


def match_market(raw: str) -> dict | None:
    return _market_index().get(name_key(raw))
