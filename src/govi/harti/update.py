"""Fetch HARTI daily bulletins that are listed on the site but not yet stored.

Shared by `govi backfill-harti-daily` (whole history) and `govi update-daily` (recent days only,
so forecasts start from the newest published price).
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from govi.harti.fetch import download
from govi.harti.ingest import DAILY_SOURCE, ingest_daily
from govi.harti.listing import DAILY_PAGE, parse_daily_listing
from govi.http import PoliteClient
from govi.models import SourceDocument

log = logging.getLogger("govi")
MAX_CONSECUTIVE_ERRORS = 5
# the server stopped answering after ~1,000 files at 1 request/s
DAILY_MIN_INTERVAL = 3.0


def stored_urls(s: Session) -> set[str]:
    return set(s.scalars(select(SourceDocument.url).where(
        SourceDocument.source == DAILY_SOURCE, SourceDocument.status == "ok")))


def daily_client() -> PoliteClient:
    return PoliteClient(min_interval=DAILY_MIN_INTERVAL, timeout=90)


def fetch_daily(s: Session, client: PoliteClient, start: dt.date, end: dt.date,
                reparse: bool = False, on_stop: Callable[[str], None] = log.warning
                ) -> dict[str, int]:
    """Download and parse the daily bulletins dated start..end that are not stored yet (all of
    them with reparse). Returns counts per outcome. Raises fetch.Refused if the server refuses
    us; stops after MAX_CONSECUTIVE_ERRORS fetch errors in a row."""
    page = client.get(DAILY_PAGE)
    page.raise_for_status()
    done = stored_urls(s)
    counts: dict[str, int] = {}
    errors_in_row = 0
    for b in parse_daily_listing(page.text):  # oldest first
        if b.start is None or not start <= b.start <= end or (b.url in done and not reparse):
            continue
        got, path = download(b, client, "daily")
        st = ingest_daily(s, b, path) if path else got
        counts[st] = counts.get(st, 0) + 1
        log.info("%s %s", b.start, st)
        errors_in_row = errors_in_row + 1 if st == "fetch_error" else 0
        if errors_in_row >= MAX_CONSECUTIVE_ERRORS:
            on_stop("repeated fetch errors; re-run later to resume")
            break
    return counts
