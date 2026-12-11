"""Polite HTTP: honest User-Agent, at most 1 request/second (per host), no retries on 403."""

import time

import httpx

from govi.config import settings


class PoliteClient:
    def __init__(self, min_interval: float = 1.0, timeout: float = 30.0):
        self.min_interval = min_interval
        self._last = 0.0
        self._client = httpx.Client(headers={"User-Agent": settings.user_agent},
                                    timeout=timeout, follow_redirects=True)

    def get(self, url: str, **kw) -> httpx.Response:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        try:
            return self._client.get(url, **kw)
        finally:
            self._last = time.monotonic()

    def close(self):
        self._client.close()
