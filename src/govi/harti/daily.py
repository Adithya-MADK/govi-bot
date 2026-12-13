"""Parser for the per-market wholesale vegetable table in HARTI's daily bulletin.

The table has one column per market and one row per crop, each cell a "lo- hi" range or "-".
Only the English page is read. Each market column carries its own date, which can be a day
older than the bulletin.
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
}
_MARKET_RE = re.compile("|".join(sorted(MARKETS, key=len, reverse=True)))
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
    dates = [d if 0 <= (bulletin_date - d).days <= 7 else bulletin_date for d in dates]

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


def parse_daily(path, bulletin_date: dt.date) -> DailyReport:
    rep = DailyReport()
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages[:4]:
            if parse_table(page_lines(page), bulletin_date, rep):
                break
        else:
            rep.issues.append("no vegetable market table found")
    if not rep.issues and len(rep.prices) < MIN_PRICES:
        rep.issues.append(f"only {len(rep.prices)} price ranges (expected >= {MIN_PRICES})")
    return rep
