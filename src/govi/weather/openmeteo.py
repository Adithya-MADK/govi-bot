"""Open-Meteo (free, no key). archive-api = history; api = forecast + last days."""

import datetime as dt

import yaml

from govi.config import settings
from govi.http import PoliteClient

ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
DAILY = "precipitation_sum,temperature_2m_max,temperature_2m_min,temperature_2m_mean"


def load_locations() -> list[dict]:
    return yaml.safe_load((settings.config_dir / "locations.yaml").read_text("utf-8"))["locations"]


def parse_daily(payload: dict, loc: dict, is_forecast: bool) -> list[dict]:
    d = payload.get("daily") or {}
    rows = []
    for i, day in enumerate(d.get("time", [])):
        rows.append(dict(location=loc["name"], latitude=loc["lat"], longitude=loc["lon"],
                         date=dt.date.fromisoformat(day),
                         rain_mm=d["precipitation_sum"][i], temp_max_c=d["temperature_2m_max"][i],
                         temp_min_c=d["temperature_2m_min"][i],
                         temp_mean_c=d["temperature_2m_mean"][i], is_forecast=is_forecast))
    return rows


def fetch_range(client: PoliteClient, loc: dict, start: dt.date, end: dt.date) -> list[dict]:
    """History for start..end (archive has ~2 day lag, so recent days use the forecast API)."""
    rows: list[dict] = []
    archive_end = min(end, dt.date.today() - dt.timedelta(days=3))
    common = {"latitude": loc["lat"], "longitude": loc["lon"], "daily": DAILY,
              "timezone": "Asia/Colombo"}
    if start <= archive_end:
        r = client.get(ARCHIVE, params={**common, "start_date": start.isoformat(),
                                        "end_date": archive_end.isoformat()})
        r.raise_for_status()
        rows += parse_daily(r.json(), loc, False)
    recent_start = max(start, archive_end + dt.timedelta(days=1))
    if recent_start <= end:
        r = client.get(FORECAST, params={**common, "start_date": recent_start.isoformat(),
                                         "end_date": end.isoformat()})
        r.raise_for_status()
        rows += parse_daily(r.json(), loc, recent_start > dt.date.today())
    return rows


def fetch_forecast(client: PoliteClient, loc: dict, days: int = 7) -> list[dict]:
    r = client.get(FORECAST, params={"latitude": loc["lat"], "longitude": loc["lon"],
                                     "daily": DAILY, "timezone": "Asia/Colombo",
                                     "past_days": 2, "forecast_days": days})
    r.raise_for_status()
    rows = parse_daily(r.json(), loc, False)
    today = dt.date.today()
    for row in rows:
        row["is_forecast"] = row["date"] > today
    return rows
