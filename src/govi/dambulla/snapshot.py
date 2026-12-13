import datetime as dt
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from govi.dambulla.source import DambullaRecord, fetch_day
from govi.http import PoliteClient
from govi.models import Commodity, DambullaSnapshot
from govi.normalise import match_commodity

LOOKBACK_DAYS = 10


@dataclass
class SnapshotResult:
    stored: dict[dt.date, int] = field(default_factory=dict)  # market date -> products
    failed: bool = False  # the source failed, so earlier days were not checked


def stored_dates(s: Session, since: dt.date) -> set[dt.date]:
    return set(s.scalars(select(DambullaSnapshot.snapshot_date)
                         .where(DambullaSnapshot.snapshot_date >= since).distinct()))


def snapshot_missing(s: Session, today: dt.date, client: PoliteClient,
                     lookback: int = LOOKBACK_DAYS) -> SnapshotResult:
    """Store every published market day in the last `lookback` days that we do not have.

    The DEC publishes late and not on every day, so a run may find nothing for today, and
    a skipped run is made up by the next one. Stored dates are not requested again.
    """
    result = SnapshotResult()
    have = stored_dates(s, today - dt.timedelta(days=lookback - 1))
    for offset in range(lookback):
        day = today - dt.timedelta(days=offset)
        if day in have:
            continue
        records = fetch_day(day, client)
        if records is None:
            result.failed = True
            break  # source is down: do not spend a timeout on every earlier day
        if records:  # [] = nothing published for that day
            result.stored[day] = store_records(s, day, records)
    return result


def store_records(s: Session, day: dt.date, recs: list[DambullaRecord]) -> int:
    """Store min/max per product under the market date the API reports."""
    ids = {c.canonical_name: c.id for c in s.query(Commodity)}
    rows_by_key: dict = {}
    for r in recs:
        com = match_commodity(r.name)
        commodity_id = ids.get(com["name"]) if com else None
        row = dict(snapshot_date=dt.date.fromisoformat(r.date[:10]) if r.date else day,
                   product_id=r.product_id, product=r.name, product_type=r.product_type,
                   commodity_id=commodity_id, min_price=r.min_price, max_price=r.max_price,
                   unit="nut" if "coconut" in r.name.lower() else "kg", raw=r.raw)
        rows_by_key[(row["snapshot_date"], r.product_id)] = row
    rows = list(rows_by_key.values())
    if rows:
        stmt = insert(DambullaSnapshot).values(rows)
        s.execute(stmt.on_conflict_do_update(
            index_elements=["snapshot_date", "product_id"],
            set_={"min_price": stmt.excluded.min_price, "max_price": stmt.excluded.max_price,
                  "raw": stmt.excluded.raw, "commodity_id": stmt.excluded.commodity_id}))
        s.commit()
    return len(rows)


def remap_commodities(s: Session) -> int:
    """Re-link stored snapshots to canonical commodities (after aliases were extended)."""
    ids = {c.canonical_name: c.id for c in s.query(Commodity)}
    changed = 0
    for row in s.scalars(select(DambullaSnapshot)):
        com = match_commodity(row.product)
        new = ids.get(com["name"]) if com else None
        if new != row.commodity_id:
            row.commodity_id = new
            changed += 1
    s.commit()
    return changed


def unmapped_products(s: Session) -> list[str]:
    return sorted(set(s.scalars(select(DambullaSnapshot.product)
                                .where(DambullaSnapshot.commodity_id.is_(None)))))
