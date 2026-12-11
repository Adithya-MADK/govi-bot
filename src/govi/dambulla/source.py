"""Dambulla Dedicated Economic Centre live price API client.

Ported from the author's agriconnect-fair-price-agent repo (dambulla_source.py): same public
endpoint, same pagination limit (100/page). Trimmed to what Govi Bot needs - one day's min/max
per product - and rewritten to use the polite client. Returns None on any failure."""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

import httpx

from govi.http import PoliteClient

logger = logging.getLogger(__name__)
BASE_URL = "https://api.dambulladec.com/api"
PAGE_SIZE = 100  # API rejects anything larger
MAX_PAGES = 5


@dataclass
class DambullaRecord:
    product_id: int
    name: str
    product_type: str | None
    min_price: float
    max_price: float
    date: str
    raw: dict


def fetch_day(day: dt.date, client: PoliteClient) -> list[DambullaRecord] | None:
    """All records for one day, or None if the source failed. [] = day not published."""
    out: list[DambullaRecord] = []
    try:
        for page in range(1, MAX_PAGES + 1):
            r = client.get(f"{BASE_URL}/prices/by-date/{day.isoformat()}",
                           params={"limit": PAGE_SIZE, "page": page})
            if r.status_code != 200:
                logger.warning("Dambulla DEC HTTP %s for %s", r.status_code, day)
                return None
            body = r.json()
            data = body.get("data", [])
            if not isinstance(data, list):
                return None
            out.extend(parse_records(data, day))
            if not (body.get("pagination") or {}).get("hasNextPage"):
                break
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("Dambulla DEC unreachable: %s", e)
        return None
    return out


def parse_records(data: list[dict], day: dt.date) -> list[DambullaRecord]:
    recs = []
    for rec in data:
        product = rec.get("product") or {}
        pid, lo, hi = product.get("id"), rec.get("min_price"), rec.get("max_price")
        if pid is None or lo is None or hi is None:
            continue
        recs.append(DambullaRecord(pid, (product.get("name") or "").strip(), product.get("type"),
                                   float(lo), float(hi), rec.get("date") or day.isoformat(), rec))
    return recs
