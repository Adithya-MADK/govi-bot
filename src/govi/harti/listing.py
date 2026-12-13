"""HARTI listing pages -> bulletin links.

File naming changes often, so URLs are always scraped from the listing page, never built.
The listing's own dates contain typos (e.g. a year of 2029), so callers must treat them as
hints and prefer the dates printed inside the PDF.
"""

import datetime as dt
import html
import re
from dataclasses import dataclass
from urllib.parse import quote

BASE = "https://www.harti.gov.lk/"
WEEKLY_PAGE = BASE + "weekly-price.php"
DAILY_PAGE = BASE + "daily-price.php"

_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_HREF = re.compile(r'href="([^"]+\.pdf)"', re.I)


@dataclass(frozen=True)
class Bulletin:
    url: str
    start: dt.date | None
    end: dt.date | None

    @property
    def cache_name(self) -> str:
        """'2026/Final English Bulletin - week 47.pdf' (year folder + file name)."""
        parts = self.url.split("/")
        return f"{parts[-2]}/{parts[-1].replace('%20', ' ')}"


def _iso(cell: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(re.sub(r"<[^>]+>", "", cell).strip())
    except ValueError:
        return None


def parse_weekly_listing(page: str) -> list[Bulletin]:
    """English weekly bulletins, one per unique file."""
    page = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    out: dict[str, Bulletin] = {}
    for row in _ROW.findall(page):
        cells = _CELL.findall(row)
        if len(cells) < 3:
            continue
        link = _HREF.search(cells[2])
        if not link or "/weekly/eng/" not in link.group(1):
            continue
        url = BASE + quote(html.unescape(link.group(1)).strip(), safe="/%()")
        out.setdefault(url, Bulletin(url, _iso(cells[0]), _iso(cells[1])))
    return list(out.values())
