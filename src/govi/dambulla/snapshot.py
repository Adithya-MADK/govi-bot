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
                   unit="kg", raw=r.raw)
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
