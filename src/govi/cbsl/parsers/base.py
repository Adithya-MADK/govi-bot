"""Shared table engine for CBSL daily price PDFs.

All layouts print numbers in column "groups" (a previous-value column + a today column per
market / price type). Instead of fragile text splitting we use the x-position of every word:
 1. read the header words above the table to find the group centres, markets, wholesale/retail;
 2. assign each number in a data row to the nearest group (so rows with a missing market,
    e.g. "Coconut oil" which Dambulla does not report, still land in the right column).
Layout subclasses differ only in how the summary is read and small header rules.
We store the TODAY value; the previous-period value is kept for display/cross-checks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber

from govi.normalise import match_commodity, match_market

NUM_RE = re.compile(r"^\d{1,3}(?:,\d{3})*\.\d{2}$|^\d+\.\d{2}$")
UNIT_RE = re.compile(r"^\(?Rs\./(kg|nut|ltr|each)\)?$", re.I)
PREV_WORDS = {"previous", "yesterday", "last"}
DATE_COL_RE = re.compile(r"^\d{1,2}-[A-Za-z]{3}$")  # "8-May" (today column in 2017 layout)
SECTION_RE = re.compile(r"^(?:[A-Z] ){2,}[A-Z]$")  # "V E G E T A B L E S"
UNIT_NAMES = {"kg": "kg", "nut": "nut", "ltr": "litre", "each": "each"}


class ParseError(Exception):
    pass


@dataclass
class W:
    text: str
    x0: float
    x1: float
    top: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Group:
    prev_cx: float
    today_cx: float
    price_type: str  # wholesale / retail
    market: str | None  # canonical market name

    @property
    def cx(self) -> float:
        return (self.prev_cx + self.today_cx) / 2


@dataclass
class ParsedPrice:
    commodity_raw: str
    commodity: str | None
    market: str
    price_type: str
    unit: str
    price: float
    prev_price: float | None
    page: int
    raw_line: str


@dataclass
class ParsedReport:
    layout: str
    report_date: object
    prices: list[ParsedPrice] = field(default_factory=list)
    unmapped_commodities: set[str] = field(default_factory=set)
    summary: str | None = None
    issues: list[str] = field(default_factory=list)  # validation problems (errors)
    warnings: list[str] = field(default_factory=list)


def _merge_split_digits(words: list[W]) -> list[W]:
    """Some CBSL PDFs print '400.00' as '4' + '00.00' (or '1' + ',200.00'). Glue them back."""
    out: list[W] = []
    i = 0
    while i < len(words):
        w = words[i]
        if (
            re.fullmatch(r"\d", w.text)
            and i + 1 < len(words)
            and re.fullmatch(r"[,\d]*\d*\.\d{2}|,\d{3}\.\d{2}", words[i + 1].text)
            and words[i + 1].x0 - w.x1 < 2.5
        ):
            n = words[i + 1]
            out.append(W(w.text + n.text, w.x0, n.x1, w.top))
            i += 2
        else:
            out.append(w)
            i += 1
    return out


def page_lines(page) -> list[list[W]]:
    # drop rotated chart labels first: they interleave with real text and split words apart
    upright = page.filter(lambda o: o["object_type"] != "char" or o.get("upright", True))
    raw = upright.extract_words(keep_blank_chars=False)
    ws = sorted((W(w["text"], w["x0"], w["x1"], w["top"]) for w in raw),
                key=lambda w: (w.top, w.x0))
    lines: list[list[W]] = []
    for w in ws:
        if lines and abs(w.top - lines[-1][0].top) <= 3:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [_merge_split_digits(sorted(ln, key=lambda w: w.x0)) for ln in lines]


def line_text(ln: list[W]) -> str:
    return " ".join(w.text for w in ln)


def is_num(t: str) -> bool:
    return bool(NUM_RE.match(t)) or t == "n.a."


def to_float(t: str) -> float | None:
    return None if t == "n.a." else float(t.replace(",", ""))


class TableParser:
    """Base parser. Subclasses set `layout` and implement `extract_summary`."""

    layout = "base"
    grid = False  # grid layouts have fixed columns + per-section market overrides

    # -- summary ---------------------------------------------------------------------------
    def extract_summary(self, pdf) -> str | None:  # pragma: no cover - overridden
        return None

    # -- header handling -----------------------------------------------------------------
    def _build_groups(self, window: list[list[W]]) -> list[Group]:
        words = [w for ln in window for w in ln]
        prevs = sorted((w for w in words if w.text.lower() in PREV_WORDS), key=lambda w: w.cx)
        todays = sorted(
            (w for w in words if w.text == "Today" or DATE_COL_RE.match(w.text)),
            key=lambda w: w.cx,
        )
        if not todays or len(prevs) != len(todays):
            raise ParseError(f"header: {len(prevs)} previous vs {len(todays)} today columns")
        n = len(todays)
        wr = sorted((w for w in words if w.text.lower() in ("wholesale", "retail")),
                    key=lambda w: w.cx)
        mk = sorted(((w, m["name"]) for w in words
                     if (m := match_market(w.text.strip(":"))) is not None),
                    key=lambda t: t[0].cx)
        centers = [(p.cx + t.cx) / 2 for p, t in zip(prevs, todays, strict=True)]

        if len(wr) == n:  # one label per group (old 2017 layout)
            types = [w.text.lower() for w in wr]
        elif len(wr) == 2 and wr[0].text.lower() != wr[1].text.lower():
            mid = (wr[0].cx + wr[1].cx) / 2
            types = [wr[0].text.lower() if c < mid else wr[1].text.lower() for c in centers]
        else:
            raise ParseError(f"header: cannot place {len(wr)} wholesale/retail labels on {n} cols")

        if len(mk) == n:
            markets = [name for _, name in mk]
        elif mk:
            markets = [min(mk, key=lambda t: abs(t[0].cx - c))[1] for c in centers]
        else:
            raise ParseError("header: no market names found")
        return [Group(p.cx, t.cx, ty, m)
                for p, t, ty, m in zip(prevs, todays, types, markets, strict=True)]

    # -- main --------------------------------------------------------------------------------
    def parse(self, path: Path, report_date) -> ParsedReport:
        rep = ParsedReport(layout=self.layout, report_date=report_date)
        with pdfplumber.open(path) as pdf:
            rep.summary = self.extract_summary(pdf)
            for pno, page in enumerate(pdf.pages, start=1):
                lines = page_lines(page)
                if not any("Commodities" in line_text(ln) and "Wholesale" in line_text(ln)
                           for ln in lines):
                    continue
                self._parse_page(pno, lines, rep)
        return rep

    def _parse_page(self, pno: int, lines: list[list[W]], rep: ParsedReport) -> None:
        groups: list[Group] | None = None
        base_markets: list[str | None] = []
        unit = "kg"
        item_top: float | None = None
        waiting = False
        for idx, ln in enumerate(lines):
            txt = line_text(ln)
            if "Commodities" in txt:
                continue
            if any(w.text == "Item" for w in ln):
                item_top, waiting = ln[0].top, True
                continue
            row = self._row(ln)
            if row is None:
                units = [w.text for w in ln]
                if units and all(UNIT_RE.match(u) for u in units):
                    unit = UNIT_NAMES[UNIT_RE.match(units[0]).group(1).lower()]
                elif groups and self.grid:
                    self._grid_override(txt, ln, groups, base_markets)
                continue
            if waiting:  # first data row after an "Item" header: read the header block
                window = [x for x in lines[:idx]
                          if item_top - 75 <= x[0].top < ln[0].top
                          and "Commodities" not in line_text(x)]
                try:
                    groups = self._build_groups(window)
                except ParseError as e:
                    rep.issues.append(f"page {pno}: {e}")
                    return
                base_markets = [g.market for g in groups]
                unit, waiting = "kg", False
            if groups is None:
                continue
            self._add_row(pno, ln, row, groups, unit, rep)

    def _grid_override(self, txt, ln, groups, base_markets):
        if SECTION_RE.match(txt):
            for g, m in zip(groups, base_markets, strict=True):
                g.market = m
            return
        for w in ln:
            m = match_market(w.text.strip(":"))
            if m:
                min(groups, key=lambda g: abs(g.cx - w.cx)).market = m["name"]

    def _row(self, ln: list[W]):
        nums = [i for i, w in enumerate(ln) if is_num(w.text)]
        if len(nums) < 2:
            return None
        first = nums[0]
        label_words = [w for w in ln[:first]]
        if not label_words or not re.match(r"[A-Za-z]", label_words[0].text):
            return None
        # every token after the label must be a number (guards against chart/legend lines)
        if any(not is_num(w.text) for w in ln[first:]):
            return None
        return label_words, [ln[i] for i in nums]

    def _add_row(self, pno, ln, row, groups, unit, rep):
        label_words, nums = row
        label_parts, row_unit = [], None
        for w in label_words:
            m = UNIT_RE.match(w.text) or re.match(r"^\(Rs\./(Each|Nut|Ltr|kg)$", w.text, re.I)
            if m:
                row_unit = UNIT_NAMES[m.group(1).lower()]
            else:
                label_parts.append(w.text)
        label = re.sub(r"\s+", " ", " ".join(label_parts)).strip()
        label = label.replace(" )", ")").strip()
        label = re.sub(r"\(\s*$", "", label).strip()
        com = match_commodity(label)
        if com is None:
            rep.unmapped_commodities.add(label)
        by_group: dict[int, list[W]] = {}
        for t in nums:
            gi = min(range(len(groups)), key=lambda i: abs(groups[i].cx - t.cx))
            by_group.setdefault(gi, []).append(t)
        raw = line_text(ln)
        for gi, toks in by_group.items():
            g = groups[gi]
            if len(toks) >= 2:
                toks = sorted(toks, key=lambda w: w.x0)
                prev_t, today_t = toks[0], toks[-1]
            else:
                t = toks[0]
                prev_t, today_t = (t, None) if abs(t.cx - g.prev_cx) < abs(t.cx - g.today_cx) \
                    else (None, t)
            today = to_float(today_t.text) if today_t else None
            prev = to_float(prev_t.text) if prev_t else None
            if today is None or g.market is None:
                continue
            rep.prices.append(ParsedPrice(
                commodity_raw=label, commodity=com["name"] if com else None, market=g.market,
                price_type=g.price_type, unit=row_unit or unit, price=today,
                prev_price=prev, page=pno, raw_line=raw))
