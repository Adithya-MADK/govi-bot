"""What did the farmer type? Crop names in Sinhala, Tamil, English or Singlish.

The bot's "crop" is what a farmer names (Potato); a "kind" is one (commodity, variety) in the price
data (Potato (Local), Welimada).
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from govi.config import settings

ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍﻿"))
FUZZY_CUTOFF = 0.72
MAX_SUGGESTIONS = 3


def normalise(text: str) -> str:
    """NFC, lowercase, no zero-width joiners; anything but letters, vowel signs and digits is a
    space. (Vowel signs are Unicode "marks", which a plain \\w regex would strip.)"""
    s = unicodedata.normalize("NFC", text).translate(ZERO_WIDTH).casefold()
    s = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in s)
    return re.sub(r"\s+", " ", s).strip()


def crop_of(commodity: str) -> str:
    """Potato (Local) and Potato (Imported) are both "Potato" to a farmer."""
    return re.sub(r" \((Local|Imported)\)$", "", commodity)


def kind_key(commodity: str, variety: str) -> str:
    return f"{commodity}|{variety}"


@dataclass(frozen=True)
class Match:
    status: str                       # found | suggest | not_modelled | other_banana | unknown
    crop: str | None = None
    kind: str | None = None           # "commodity|variety" when the words say which one
    suggestions: tuple[str, ...] = ()


SOUR_BANANA = "Banana (Sour)"


@dataclass(frozen=True)
class Target:
    crop: str                         # crop name, or the unmodelled crop's name
    kind: str | None = None
    status: str = "found"             # found | not_modelled | other_banana


class Matcher:
    def __init__(self, aliases: dict, display: dict):
        """aliases: crop_aliases.yaml; display: bot_text.yaml (its names can be typed too)."""
        self.filler = {normalise(w) for w in aliases["filler"]}
        self.index: dict[str, Target] = {}
        for crop, words in aliases["not_modelled"].items():
            for w in words:
                self._add(w, Target(crop, status="not_modelled"))
        for w in aliases["other_bananas"]:
            self._add(w, Target(SOUR_BANANA, status="other_banana"))
        for crop, words in aliases["crops"].items():
            for w in [crop, *words, *display["crops"].get(crop, {}).values()]:
                self._add(w, Target(crop))
        for kind, words in aliases["types"].items():
            crop = crop_of(kind.split("|")[0])
            for w in words:
                self._add(w, Target(crop, kind))

    def _add(self, word: str, target: Target) -> None:
        key = normalise(word)
        if not key:
            return
        self.index[key] = target
        if " " in key:                # "lokulunu" for "loku lunu"
            self.index.setdefault(key.replace(" ", ""), target)

    def match(self, text: str) -> Match:
        full = normalise(text)
        words = [w for w in full.split() if w not in self.filler]
        if not words:
            return Match("unknown")
        for phrase in (full, " ".join(words), "".join(words)):
            if phrase in self.index:
                return self._found(self.index[phrase])
        hits = self._inside(words)
        if len({h.crop for h in hits}) == 1:  # the most specific: "kolikuttu banana"
            return self._found(next((h for h in hits if h.status != "found"), None)
                               or next((h for h in hits if h.kind), hits[0]))
        if hits:                      # two different crops in one message
            crops = tuple(dict.fromkeys(h.crop for h in hits if h.status == "found"))
            if crops:
                return Match("suggest", suggestions=crops[:MAX_SUGGESTIONS])
        return self._close(words)

    @staticmethod
    def _found(t: Target) -> Match:
        return Match(t.status, t.crop, t.kind)

    def _inside(self, words: list[str]) -> list[Target]:
        """Known names among other words, longest first and not overlapping, so "rathu lunu" is
        red onion and not also "lunu"."""
        used: set[int] = set()
        hits = []
        for size in range(len(words), 0, -1):
            for i in range(len(words) - size + 1):
                span = set(range(i, i + size))
                t = self.index.get(" ".join(words[i:i + size]))
                if t and not span & used:
                    used |= span
                    hits.append(t)
        return hits

    def _close(self, words: list[str]) -> Match:
        keys = [k for k, t in self.index.items() if t.status == "found"]
        found: list[str] = []
        for q in dict.fromkeys([" ".join(words), *words]):
            for k in difflib.get_close_matches(q, keys, n=8, cutoff=FUZZY_CUTOFF):
                if self.index[k].crop not in found:
                    found.append(self.index[k].crop)
        if found:
            return Match("suggest", suggestions=tuple(found[:MAX_SUGGESTIONS]))
        return Match("unknown")


def load_yaml(name: str, config_dir: Path | None = None) -> dict:
    return yaml.safe_load(((config_dir or settings.config_dir) / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def default_matcher() -> Matcher:
    return Matcher(load_yaml("crop_aliases.yaml"), load_yaml("bot_text.yaml"))
