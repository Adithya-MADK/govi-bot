import datetime as dt

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from govi.dambulla.source import fetch_day
from govi.http import PoliteClient
from govi.models import Commodity, DambullaSnapshot
from govi.normalise import match_commodity


def snapshot_day(s: Session, day: dt.date, client: PoliteClient) -> int | None:
    """Store min/max per product for `day`. Returns rows stored, None if the source failed."""
    recs = fetch_day(day, client)
    if recs is None:
        return None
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
    from sqlalchemy import select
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
    from sqlalchemy import select
    return sorted(set(s.scalars(select(DambullaSnapshot.product)
                                .where(DambullaSnapshot.commodity_id.is_(None)))))
