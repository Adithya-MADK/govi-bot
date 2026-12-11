import datetime as dt

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from govi.http import PoliteClient
from govi.models import WeatherDaily
from govi.weather.openmeteo import fetch_forecast, fetch_range, load_locations


def upsert(s: Session, rows: list[dict]) -> int:
    if not rows:
        return 0
    stmt = insert(WeatherDaily).values(rows)
    s.execute(stmt.on_conflict_do_update(
        index_elements=["location", "date"],
        set_={k: getattr(stmt.excluded, k) for k in
              ("rain_mm", "temp_max_c", "temp_min_c", "temp_mean_c", "is_forecast")}))
    s.commit()
    return len(rows)


def ingest_history(s: Session, client: PoliteClient, start: dt.date, end: dt.date) -> int:
    return sum(upsert(s, fetch_range(client, loc, start, end)) for loc in load_locations())


def ingest_recent_and_forecast(s: Session, client: PoliteClient, days: int = 7) -> int:
    return sum(upsert(s, fetch_forecast(client, loc, days)) for loc in load_locations())
