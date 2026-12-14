"""Parser for the HARTI weekly bulletin (English).

Parsed: Table 06 (wholesale vegetables by market), Table 07 (retail vegetables by market)
and Table 16 (farmgate prices by producing area). All prices are min-max ranges.

Tables 06/07 are grids: a header line of crop names, then one line per market with one
"lo- hi" or "-" cell per crop. Columns are matched by position, using the rows that have
every cell, so a blank cell does not shift the others.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from statistics import median

import pdfplumber

from govi.cbsl.parsers.base import W, page_lines
from govi.normalise import match_commodity, match_market

MIN_VEG_ROWS = 50
DASHES = str.maketrans({"−": "-", "–": "-", "—": "-"})
_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|#+"
CELL = re.compile(rf"(?<![\w#.])(?:({_NUM})\s*-\s*({_NUM})|({_NUM})\s+({_NUM})|(-))(?![\w#.])")
TITLE = re.compile(r"^\s*Table\s*0?(\d{1,2})\b(.*)$", re.M)
# header phrase -> canonical commodity (longest phrase wins)
COLUMNS = [
    "Butter Beans", "Green Beans", "Carrot", "Leeks", "Beetroot", "Beet Root", "Knolkhol",
    "Knol Khol", "Raddish", "Radish", "Cabbage", "Tomato", "Ladies Fingers", "Brinjal",
    "Capsicum", "Pumpkin", "Cucumber", "Bitter Gourd", "Snake Gourd", "Drumstick", "Luffa",
    "Long Beans", "Ash Plantain", "Green Chillies", "Lime", "Sweet Potatoes", "Sweet Potatoe",
    "Sweet Potato",
    "Manioc", "Mukunuwenna", "Kankun", "Gotukola", "Large", "Small",
]
MONTHS = {m: i for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}


class NotEnglish(Exception):
    """The file holds no English tables (e.g. a Sinhala bulletin filed under English)."""


@dataclass(frozen=True)
class RangePrice:
    market: str
    commodity: str
    price_type: str
    unit: str
    low: float
    high: float


@dataclass
class WeeklyReport:
    start: dt.date | None = None
    end: dt.date | None = None
    prices: list[RangePrice] = field(default_factory=list)
    unmapped_markets: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def parse_week_dates(line: str) -> tuple[dt.date, dt.date] | None:
    """'Week 47: 20 - 26 Nov 2026', '31 December 2021 - 06 January 2022', '30 Oct - Nov 05 2026'."""
    m = re.search(r"Week\s*\d+\s*:?\s*(.+)", line.translate(DASHES))
    if not m:
        return None
    days, months, year = [], [], None
    for tok in re.findall(r"[A-Za-z]+|\d+", m.group(1)):
        if tok.isdigit():
            if len(tok) == 4:
                year = int(tok)
            elif len(tok) <= 2:
                days.append(int(tok))
        elif tok[:3].lower() in MONTHS:
            months.append(MONTHS[tok[:3].lower()])
    if len(days) != 2 or not months or year is None:
        return None
    m1, m2 = months[0], months[-1]
    try:
        end = dt.date(year, m2, days[1])
        start = dt.date(year - 1 if m1 > m2 else year, m1, days[0])
    except ValueError:
        return None
    return (start, end) if 3 <= (end - start).days <= 9 else None


def table_type(title_rest: str) -> str | None:
    """Price type from the title wording. Table *numbers* changed in 2017 (before then
    Table 05 was wholesale and Table 06 retail vegetables), so they cannot be trusted."""
    t = title_rest.lower()
    if "farm" in t:
        return "farmgate"
    if "vegetable" not in t or "selected" not in t:
        return None
    if "wholesale" in t:
        return "wholesale"
    return "retail" if "retail" in t else None


def header_columns(text: str) -> list[str]:
    words = re.findall(r"[a-z]+", text.lower())
    phrases = sorted((c.lower().split() for c in COLUMNS), key=len, reverse=True)
    names = {c.lower(): c for c in COLUMNS}
    out, i = [], 0
    while i < len(words):
        for p in phrases:
            if words[i:i + len(p)] == p:
                out.append(names[" ".join(p)])
                i += len(p)
                break
        else:
            i += 1
    return out


def _number(s: str) -> float | None:
    return None if s.startswith("#") else float(s.replace(",", ""))


def split_row(line: list[W]) -> tuple[str, list[tuple[float, float | None, float | None]]]:
    """(label, [(x centre, low, high)]). An empty cell is (x, None, None)."""
    text, spans = "", []
    for w in line:
        start = len(text) + (1 if text else 0)
        text = f"{text} {w.text.translate(DASHES)}" if text else w.text.translate(DASHES)
        spans.append((start, len(text), w))
    cells, first = [], len(text)
    for m in CELL.finditer(text):
        hit = [w for a, b, w in spans if a < m.end() and b > m.start()]
        x = (hit[0].x0 + hit[-1].x1) / 2
        lo, hi = m.group(1) or m.group(3), m.group(2) or m.group(4)
        cells.append((x, _number(lo) if lo else None, _number(hi) if hi else None))
        first = min(first, m.start())
    label = re.sub(r"^[\d\s]+(?=[A-Za-z])", "", text[:first]).strip()  # stray page numbers
    return label, cells


def parse_grid(lines: list[list[W]], price_type: str, rep: WeeklyReport) -> None:
    columns: list[str] = []
    rows: list[tuple[str, list]] = []

    def flush():
        if columns and rows:
            _emit(columns, rows, price_type, rep)
        rows.clear()

    for line in lines:
        label, cells = split_row(line)
        if not cells:
            found = header_columns(label)
            if len(found) >= 2:
                flush()
                columns = found
        elif columns and re.match(r"[A-Za-z]", label):
            rows.append((label, cells))
    flush()


def _emit(columns, rows, price_type, rep) -> None:
    n = len(columns)
    full = [cells for _, cells in rows if len(cells) == n]
    if not full:
        rep.warnings.append(f"{price_type}: no complete row under {columns}")
        return
    centres = [median(c[i][0] for c in full) for i in range(n)]
    for label, cells in rows:
        if len(cells) > n:
            rep.warnings.append(f"{price_type}: {label}: {len(cells)} cells for {n} columns")
            continue
        if "," in label:  # footnote such as "Colombo, ... - Gotukola Price Rs/Kg"
            continue
        market = match_market(label)
        if market is None:
            rep.unmapped_markets.add(label)
            continue
        for x, lo, hi in cells:
            col = columns[min(range(n), key=lambda i: abs(centres[i] - x))]
            _add(rep, market["name"], col, price_type, lo, hi)


def _add(rep, market: str, column: str, price_type: str, lo, hi) -> None:
    if lo is None or hi is None:
        return
    unit = "nut" if column in ("Large", "Small") else "kg"
    name = f"Coconut ({column})" if unit == "nut" else column
    com = match_commodity(name)
    if com is None:
        rep.warnings.append(f"unmapped commodity: {name}")
        return
    if not (0 < lo <= hi <= 20000):
        rep.warnings.append(f"{price_type}: {market} {name}: bad range {lo}-{hi}")
        return
    rep.prices.append(RangePrice(market, com["name"], price_type, unit, lo, hi))


def parse_farmgate_column(lines: list[list[W]], rep: WeeklyReport) -> None:
    """One of the three side-by-side columns: a crop heading, then 'Area lo- hi average'."""
    commodity: str | None = None
    for line in lines:
        text = " ".join(w.text for w in line).translate(DASHES).strip()
        m = re.match(rf"^([A-Za-z'’./ ]+?)\s+(?:({_NUM})\s*-\s*({_NUM})|-)", text)
        if not m:
            com = match_commodity(text)
            commodity = com["name"] if com else None
            continue
        if commodity is None or m.group(2) is None:
            continue
        market = match_market(m.group(1))
        if market is None:
            rep.unmapped_markets.add(m.group(1))
            continue
        _add(rep, market["name"], commodity, "farmgate",
             _number(m.group(2)), _number(m.group(3)))


def _farmgate_page(page, rep: WeeklyReport) -> None:
    heads = sorted(w["x0"] for w in page.extract_words() if w["text"].upper() == "COMMODITY")
    if len(heads) < 2:
        rep.warnings.append("farmgate: column headings not found")
        return
    # crop names start a little left of each 'COMMODITY' heading
    edges = [0, *[x - 14 for x in heads[1:]], page.width]
    for left, right in zip(edges, edges[1:], strict=False):
        column = page.filter(lambda o, a=left, b=right: o["object_type"] != "char"
                             or a <= o["x0"] < b)
        parse_farmgate_column(page_lines(column), rep)


def parse_weekly(path) -> WeeklyReport:
    rep = WeeklyReport()
    english = False
    types: dict[str, str | None] = {}  # table number -> type, for "(Contd.)" pages
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            head = "\n".join((page.extract_text() or "").split("\n")[:4])
            title = TITLE.search(head)
            if not title:
                continue
            english = True
            number, rest = title.group(1), title.group(2)
            if "contd" not in rest.lower():
                types[number] = table_type(rest)
            price_type = types.get(number)
            if price_type is None:
                continue
            if rep.start is None:
                for line in head.split("\n"):
                    if dates := parse_week_dates(line):
                        rep.start, rep.end = dates
            if price_type == "farmgate":
                _farmgate_page(page, rep)
                break  # the last table we read; only annexes follow
            else:
                parse_grid(page_lines(page), price_type, rep)
    if not english:
        raise NotEnglish(str(path))
    veg = sum(p.price_type != "farmgate" for p in rep.prices)
    if veg < MIN_VEG_ROWS:
        rep.issues.append(f"only {veg} vegetable price ranges (expected >= {MIN_VEG_ROWS})")
    return rep
