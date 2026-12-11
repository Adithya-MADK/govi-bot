"""Download (with cache) of one day's CBSL report.

Outcomes: ok (PDF cached) | not_found (every candidate 404 -> non-trading day)
          | fetch_error (403/5xx/network/not a PDF: NOT assumed to be a holiday, retried next run).
Cached files live flat in data/raw/cbsl/ under the served file name, so nothing is downloaded twice.
"""

import datetime as dt
from dataclasses import dataclass
from pathlib import Path

import httpx

from govi.cbsl.urls import candidate_filenames, url_for
from govi.config import settings
from govi.http import PoliteClient

RAW = settings.raw_dir / "cbsl"


@dataclass
class FetchResult:
    status: str  # ok / not_found / fetch_error
    path: Path | None = None
    url: str | None = None
    error: str | None = None
    from_cache: bool = False


def cached_file(d: dt.date) -> Path | None:
    for name in candidate_filenames(d):
        p = RAW / name
        if p.exists() and p.stat().st_size > 1000:
            return p
    return None


def fetch_report(d: dt.date, client: PoliteClient) -> FetchResult:
    hit = cached_file(d)
    if hit:
        return FetchResult("ok", hit, url_for(hit.name), from_cache=True)
    RAW.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for name in candidate_filenames(d):
        url = url_for(name)
        try:
            r = client.get(url)
        except httpx.HTTPError as e:
            errors.append(f"{name}: {type(e).__name__}")
            continue
        if r.status_code == 404:
            continue
        if r.status_code == 200 and r.content[:5] == b"%PDF-":
            path = RAW / name
            path.write_bytes(r.content)
            return FetchResult("ok", path, url)
        errors.append(f"{name}: HTTP {r.status_code}")
    if errors:
        return FetchResult("fetch_error", error="; ".join(errors))
    return FetchResult("not_found")
