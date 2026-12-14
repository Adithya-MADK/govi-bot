"""Download HARTI PDFs into data/raw/harti/ (cached: nothing is downloaded twice)."""

from pathlib import Path

import httpx

from govi.config import settings
from govi.harti.listing import Bulletin
from govi.http import PoliteClient

RAW = settings.raw_dir / "harti"


class Refused(Exception):
    """The server is refusing us (403/429). Stop; do not work around it."""


def download(b: Bulletin, client: PoliteClient, folder: str = "weekly") -> tuple[str, Path | None]:
    """('ok'|'cached'|'not_found'|'fetch_error', path)."""
    path = RAW / folder / b.cache_name
    if path.exists() and path.stat().st_size > 1000:
        return "cached", path
    try:
        r = client.get(b.url)
    except httpx.HTTPError:
        return "fetch_error", None
    if r.status_code in (403, 429):
        raise Refused(f"HTTP {r.status_code} for {b.url}")
    if r.status_code == 404:
        return "not_found", None
    if r.status_code != 200 or r.content[:5] != b"%PDF-":
        return "fetch_error", None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    return "ok", path
