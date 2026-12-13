"""Store parsed HARTI weekly bulletins (idempotent)."""

import hashlib
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from govi.harti.listing import Bulletin
from govi.harti.weekly import NotEnglish, parse_weekly
from govi.models import Commodity, Market, RangePriceRow, SourceDocument

SOURCE = "harti_weekly"


def ingest_weekly(s: Session, b: Bulletin, path: Path) -> str:
    """Parse one bulletin and store it. Returns the document status."""
    rep, error, status = None, None, "ok"
    try:
        rep = parse_weekly(path)
    except NotEnglish:
        status = "not_english"
    except Exception as e:  # noqa: BLE001 - any parser crash is recorded, not fatal
        status, error = "parse_failed", f"{type(e).__name__}: {e}"

    start = (rep.start if rep else None) or b.start
    end = (rep.end if rep else None) or b.end
    if start is None or end is None or not 2014 <= start.year <= 2100:
        return "no_date"
    if rep:
        if rep.issues:
            status = "parse_failed"
        notes = rep.issues + rep.warnings
        if rep.unmapped_markets:
            notes.append(f"unmapped markets: {sorted(rep.unmapped_markets)}")
        error = "; ".join(notes)[:4000] or None

    have = s.scalar(select(SourceDocument).where(SourceDocument.source == SOURCE,
                                                 SourceDocument.report_date == start))
    if have and have.status == "ok" and status != "ok":
        return status  # never replace a good week with a failed duplicate
    vals = dict(source=SOURCE, report_date=start, url=b.url, local_path=str(path),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(), layout_version="weekly",
                status=status, error=error, row_count=len(rep.prices) if rep else None)
    stmt = insert(SourceDocument).values(**vals).on_conflict_do_update(
        index_elements=["source", "report_date"],
        set_={k: v for k, v in vals.items() if k not in ("source", "report_date")},
    ).returning(SourceDocument.id)
    doc_id = s.execute(stmt).scalar_one()

    s.execute(delete(RangePriceRow).where(RangePriceRow.document_id == doc_id))
    if status == "ok":
        commodities = {c.canonical_name: c.id for c in s.scalars(select(Commodity))}
        markets = {m.name: m.id for m in s.scalars(select(Market))}
        rows = {}
        for p in rep.prices:
            rows[(p.commodity, p.market, p.price_type)] = dict(
                period_start=start, period_end=end, commodity_id=commodities[p.commodity],
                market_id=markets[p.market], price_type=p.price_type, unit=p.unit,
                min_price=p.low, max_price=p.high, source=SOURCE, document_id=doc_id)
        s.execute(insert(RangePriceRow).values(list(rows.values())).on_conflict_do_nothing())
    s.commit()
    return status
