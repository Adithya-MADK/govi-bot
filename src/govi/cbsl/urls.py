"""CBSL daily price report URL variants found so far (all English):
  A  price_report_YYYYMMDD_e.pdf                 2025-2026 (and later years)
  B  price_report_YYYYMMDDe.pdf                  2016-2019 and some in between
  C  Daily Price Report - DD MM YYYY.pdf         early 2017 (Jan-May)
  D  Daily Price Report - DD MM YYYY_0.pdf       C re-uploaded (Drupal adds _0 for duplicates)
Which variant applies to which dates is not documented, so each date tries the likely ones
first and is declared a non-trading day only if every candidate returns 404."""

import datetime as dt
from urllib.parse import quote

BASE = "https://www.cbsl.gov.lk/sites/default/files/cbslweb_documents/statistics/pricerpt/"


def candidate_filenames(d: dt.date) -> list[str]:
    ymd = d.strftime("%Y%m%d")
    a = f"price_report_{ymd}_e.pdf"
    b = f"price_report_{ymd}e.pdf"
    c = f"Daily Price Report - {d:%d %m %Y}.pdf"
    dd = f"Daily Price Report - {d:%d %m %Y}_0.pdf"
    if d < dt.date(2017, 6, 1):
        return [c, b, dd, a]
    if d < dt.date(2020, 1, 1):
        return [b, a, c]
    return [a, b]


def url_for(filename: str) -> str:
    return BASE + quote(filename)
