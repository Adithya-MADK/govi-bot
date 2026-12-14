"""Parser for the per-market wholesale vegetable table in HARTI's daily bulletin.

Two layouts. The usual one has one column per market and one row per crop, each cell a "lo- hi"
range or "-", with a date per market column that can be a day older than the bulletin. Some
2022-23 bulletins instead have separate Min and Max columns per market, and a footnote dating
the night markets' prices. Only English pages are read.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from statistics import median

import pdfplumber

from govi.cbsl.parsers.base import W, page_lines
from govi.harti.weekly import split_row
from govi.normalise import match_commodity

MIN_PRICES = 40
# header spellings (spaces removed, lowercase) -> market. Words are often glued together.
MARKETS = {
    "peliyagoda": "Peliyagoda", "pettah": "Pettah", "petha": "Pettah", "kandy": "Kandy",
    "dambulla": "Dambulla", "meegoda": "Meegoda", "norochchole": "Norochchole",
    "thambuththegama": "Thambuththegama", "tthegama": "Thambuththegama",
    "keppetipola": "Keppetipola",
    "kappetipola": "Keppetipola", "keppatipola": "Keppetipola", "kappatipola": "Keppetipola",
    "nuwaraeliya": "Nuwara Eliya", "bandarawela": "Bandarawela", "veyangoda": "Veyangoda",
    "megoda": "Meegoda", "thambuththegam": "Thambuththegama", "peliyagod": "Peliyagoda",
    "veyangod": "Veyangoda",
}
_MARKET_RE = re.compile("|".join(sorted(MARKETS, key=len, reverse=True)))
_FOOT_DATE = re.compile(r"previous day night \((\d{1,2}/\d{1,2}/\d{4})\)")
_NUMBER = re.compile(r"[\d,]+(\.\d+)?")
_DATE = re.compile(r"(\d{4})[./-](\d{1,2})[./-](\d{1,2})|(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})")

# row label (letters only) -> (canonical commodity, variety) where the two differ
ROWS = {
    "beetrootneliya": ("Beetroot", "N'Eliya"),
    "cabbageneliya": ("Cabbage", "N'Eliya"),
    "cabbagekandy": ("Cabbage", "Kandy"),
    "brinjalsvillage": ("Brinjal", "Village"),
    "brinjalsother": ("Brinjal", "Other"),
    "bittergourdvillage": ("Bitter Gourd", "Village"),
    "bittergourdother": ("Bitter Gourd", "Other"),
    "eggplant": ("Elabatu", ""),  # the Sinhala page says elabatu, not brinjal
    "dambalawingbeans": ("Winged Bean", ""),
    "thithbatu": ("Thibbatu", ""),
    "gingerly": ("Gingelly", ""),
    "soya": ("Soya Bean", ""),
    "potatoimported": ("Potato (Imported)", ""),
    "potatowelimada": ("Potato (Local)", "Welimada"),
    "potatonuwaraeliya": ("Potato (Local)", "N'Eliya"),
    # Min/Max layout spellings; "up country" beet is the N'Eliya row of the usual layout
    "beetlowcountry": ("Beetroot", ""),
    "beetupcountry": ("Beetroot", "N'Eliya"),
    "laddiesfingers": ("Ladies Fingers", ""),
    "bittergourd": ("Bitter Gourd", ""),
    "longbean": ("Long Beans", ""),
    "greenchillie": ("Green Chilli", ""),
    "importedbigonion": ("Big Onion (Imported)", ""),
    "importedpotato": ("Potato (Imported)", ""),
    "sweetpotato": ("Sweet Potato", ""),
    "drumstic": ("Drumstick", ""),
    "bonionimported": ("Big Onion (Imported)", ""),
    "bigonionlocal": ("Big Onion (Local)", ""),
    "ambul": ("Banana (Sour)", ""),
    "ambulrskg": ("Banana (Sour)", ""),
    "papayarskg": ("Papaw", ""),
}
# priced per fruit or in mixed units: not stored
SKIP = ("kolikuttu", "seeni", "anamalu", "passion", "otherfruits", "pineapple", "medium",
        "small", "mango", "karatha", "woodapple", "avocado", "orange", "banana")


@dataclass(frozen=True)
class DailyPrice:
    date: dt.date
    market: str
    commodity: str
    variety: str
    low: float
    high: float


@dataclass
class DailyReport:
    prices: list[DailyPrice] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def header_markets(text: str) -> list[str] | None:
    """Markets in column order, or None if the header has a name we do not know."""
    joined = re.sub(r"[^a-z]", "", text.lower().replace("variety", "").replace("market", ""))
    joined = joined.replace("norochcholtehambuththegama", "norochcholethambuththegama")
    if _MARKET_RE.sub("", joined):
        return None
    return [MARKETS[m] for m in _MARKET_RE.findall(joined)]


def header_dates(text: str) -> list[dt.date]:
    out = []
    for m in _DATE.finditer(text):
        y, mo, d = (m[1], m[2], m[3]) if m[1] else (m[6], m[5], m[4])
        try:
            out.append(dt.date(int(y) + (2000 if len(y) == 2 else 0), int(mo), int(d)))
        except ValueError:
            continue
    return out


def column_date(d: dt.date, bulletin_date: dt.date) -> dt.date | None:
    """The date a market column means, or None if it cannot be made to fit the bulletin.

    A column is at most a week older than its bulletin. Headers that are not have usually kept
    last year, or have day and month swapped.
    """
    def fits(x: dt.date) -> bool:
        return 0 <= (bulletin_date - x).days <= 7

    if fits(d):
        return d
    for month, day in ((d.month, d.day), (d.day, d.month)):
        for year in (bulletin_date.year, bulletin_date.year - 1):
            try:
                if fits(x := dt.date(year, month, day)):
                    return x
            except ValueError:
                continue
    return None


def row_crop(label: str) -> tuple[str, str] | None:
    key = re.sub(r"[^a-z]", "", label.lower())
    if key in ROWS:
        return ROWS[key]
    if key.startswith(SKIP):
        return None
    com = match_commodity(label)
    return (com["name"], "") if com else None


def parse_table(lines: list[list[W]], bulletin_date: dt.date, rep: DailyReport) -> bool:
    """Parse one page. Returns False if it does not hold the English vegetable table."""
    texts = [" ".join(w.text for w in ln) for ln in lines]
    start = next((i for i, t in enumerate(texts) if t.startswith("Variety")), None)
    if start is None:
        return False
    markets = header_markets(texts[start])
    if not markets:
        rep.issues.append(f"unknown market column in header: {texts[start]}")
        return True
    n = len(markets)
    dates = next((d for t in reversed(texts[max(0, start - 3):start])
                  if len(d := header_dates(t)) == n), [bulletin_date] * n)
    fixed = {d: column_date(d, bulletin_date) for d in dates}
    for d, x in sorted(fixed.items()):
        if x is None:
            rep.warnings.append(f"column date {d} does not fit bulletin date {bulletin_date}")
        elif x != d:
            rep.warnings.append(f"column date {d} read as {x}")
    dates = [fixed[d] or bulletin_date for d in dates]

    rows = []
    for line in lines[start + 1:]:
        label, cells = split_row(line)
        if cells and re.match(r"[A-Za-z]", label):
            rows.append((label, cells))
    full = [c for _, c in rows if len(c) == n]
    if not full:
        rep.issues.append(f"no row with all {n} market cells")
        return True
    centres = [median(c[i][0] for c in full) for i in range(n)]
    for label, cells in rows:
        crop = row_crop(label)
        if not any(lo or hi for _, lo, hi in cells):
            continue
        if crop is None:
            if not re.sub(r"[^a-z]", "", label.lower()).startswith(SKIP):
                rep.warnings.append(f"unmapped row: {label}")
            continue
        if len(cells) > n:
            rep.warnings.append(f"{label}: {len(cells)} cells for {n} columns")
            continue
        for x, lo, hi in cells:
            if lo is None or hi is None:
                continue
            i = min(range(n), key=lambda k: abs(centres[k] - x))
            if not 0 < lo <= hi <= 20000:
                rep.warnings.append(f"{markets[i]} {label}: bad range {lo}-{hi}")
                continue
            rep.prices.append(DailyPrice(dates[i], markets[i], *crop, lo, hi))
    return True


def parse_minmax(lines: list[list[W]], bulletin_date: dt.date, rep: DailyReport) -> bool:
    """The layout with Min and Max columns. Returns False if the page does not hold it."""
    texts = [" ".join(w.text for w in ln) for ln in lines]
    sub = next((i for i, ln in enumerate(lines) if i and len(ln) >= 4
                and {w.text for w in ln} == {"Min", "Max"}), None)
    if sub is None:
        return False
    header = re.sub(r"^(Serial )?Item ", "", texts[sub - 1])
    markets = header_markets(header)
    if not markets or len(lines[sub]) != 2 * len(markets):
        rep.issues.append(f"unknown market column in header: {texts[sub - 1]}")
        return True
    centres = [w.cx for w in lines[sub]]
    left = centres[0] - (centres[1] - centres[0]) / 2

    # the file name is sometimes a year out: believe the title if the footnote backs it up
    title = next((d[0] for t in texts[:sub] if len(d := header_dates(t)) == 1), None)
    foot = next((t for t in texts if _FOOT_DATE.search(t)), "")
    night = header_dates(_FOOT_DATE.search(foot)[1])[0] if foot else None
    date = bulletin_date
    if title and title != bulletin_date:
        if night and 0 <= (title - night).days <= 7:
            date = title
        rep.warnings.append(f"title date {title}, file name date {bulletin_date}, used {date}")
    if night is None or not 0 <= (date - night).days <= 7:
        night = date
    night_markets = {m for m in markets if m in foot}

    for line in lines[sub + 1:]:
        # a long crop name can run into the first column, so split on digits, not position
        label = " ".join(w.text for w in line if not _NUMBER.fullmatch(w.text))
        cells = {}
        for w in line:
            if w.cx >= left and _NUMBER.fullmatch(w.text):
                i = min(range(len(centres)), key=lambda k: abs(centres[k] - w.cx))
                cells[i] = float(w.text.replace(",", ""))
        if not cells or not re.match(r"[A-Za-z]", label):
            continue
        crop = row_crop(label)
        if crop is None:
            rep.warnings.append(f"unmapped row: {label}")
            continue
        for i, market in enumerate(markets):
            lo, hi = cells.get(2 * i), cells.get(2 * i + 1)
            if lo is None and hi is None:
                continue
            if lo is None or hi is None or not 0 < lo <= hi <= 20000:
                rep.warnings.append(f"{market} {label}: bad range {lo}-{hi}")
                continue
            day = night if market in night_markets else date
            rep.prices.append(DailyPrice(day, market, *crop, lo, hi))
    return True


def parse_daily(path, bulletin_date: dt.date) -> DailyReport:
    rep = DailyReport()
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages[:4]:
            lines = page_lines(page)
            if parse_table(lines, bulletin_date, rep) or parse_minmax(lines, bulletin_date, rep):
                break
        else:
            rep.issues.append("no vegetable market table found")
    if not rep.issues and len(rep.prices) < MIN_PRICES:
        rep.issues.append(f"only {len(rep.prices)} price ranges (expected >= {MIN_PRICES})")
    return rep
