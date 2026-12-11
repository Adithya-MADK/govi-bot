"""Seed reference data and store parsed reports in Postgres (idempotent)."""

import datetime as dt
import hashlib

import yaml
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from govi.cbsl.fetch import FetchResult
from govi.cbsl.parsers.base import ParsedReport
from govi.config import settings
from govi.models import (
    Commodity,
    CommodityAlias,
    Market,
    MarketAlias,
    Price,
    ReportSummary,
    SourceDocument,
    UnmappedName,
)
from govi.normalise import name_key


def seed_reference(s: Session) -> None:
    cfg = settings.config_dir
    for c in yaml.safe_load((cfg / "commodities.yaml").read_text(encoding="utf-8"))["commodities"]:
        com = s.scalar(select(Commodity).where(Commodity.canonical_name == c["name"]))
        if com is None:
            com = Commodity(canonical_name=c["name"], category=c["category"])
            s.add(com)
            s.flush()
        have = {a.alias for a in s.scalars(select(CommodityAlias)
                                           .where(CommodityAlias.commodity_id == com.id))}
        for a in [c["name"], *c.get("aliases", [])]:
            if name_key(a) not in have and not s.scalar(
                    select(CommodityAlias).where(CommodityAlias.alias == name_key(a))):
                s.add(CommodityAlias(commodity_id=com.id, alias=name_key(a)))
    for m in yaml.safe_load((cfg / "markets.yaml").read_text(encoding="utf-8"))["markets"]:
        mk = s.scalar(select(Market).where(Market.name == m["name"]))
        if mk is None:
            mk = Market(name=m["name"], kind=m["kind"], district=m.get("district"),
                        latitude=m.get("lat"), longitude=m.get("lon"))
            s.add(mk)
            s.flush()
        for a in [m["name"], *m.get("aliases", [])]:
            if not s.scalar(select(MarketAlias).where(MarketAlias.alias == name_key(a))):
                s.add(MarketAlias(market_id=mk.id, alias=name_key(a)))
    s.commit()


def _ids(s: Session):
    com = {c.canonical_name: c.id for c in s.scalars(select(Commodity))}
    mk = {m.name: m.id for m in s.scalars(select(Market))}
    return com, mk


def record_document(s: Session, d: dt.date, res: FetchResult, rep: ParsedReport | None,
                    error: str | None = None) -> SourceDocument:
    status = {"ok": "ok", "not_found": "not_found", "fetch_error": "fetch_error"}[res.status]
    if res.status == "ok" and (rep is None or rep.issues):
        status = "parse_failed"
    sha = hashlib.sha256(res.path.read_bytes()).hexdigest() if res.path else None
    vals = dict(source="cbsl", report_date=d, url=res.url, local_path=str(res.path or ""),
                sha256=sha, layout_version=rep.layout if rep else None, status=status,
                error=error or res.error or ("; ".join(rep.issues) if rep and rep.issues else None),
                row_count=len(rep.prices) if rep else None)
    stmt = insert(SourceDocument).values(**vals).on_conflict_do_update(
        index_elements=["source", "report_date"],
        set_={k: v for k, v in vals.items() if k not in ("source", "report_date")})
    s.execute(stmt)
    s.flush()
    return s.scalar(select(SourceDocument).where(SourceDocument.source == "cbsl",
                                                 SourceDocument.report_date == d))


def store_report(s: Session, d: dt.date, res: FetchResult, rep: ParsedReport) -> SourceDocument:
    doc = record_document(s, d, res, rep)
    for raw in rep.unmapped_commodities:
        stmt = insert(UnmappedName).values(kind="commodity", raw_name=raw, first_seen=d)
        s.execute(stmt.on_conflict_do_update(
            index_elements=["kind", "raw_name"],
            set_={"occurrences": UnmappedName.occurrences + 1}))
    if doc.status == "ok":
        com_ids, mk_ids = _ids(s)
        rows = [dict(report_date=d, commodity_id=com_ids[p.commodity], market_id=mk_ids[p.market],
                     price_type=p.price_type, unit=p.unit, price=p.price, source="cbsl",
                     source_url=res.url, document_id=doc.id)
                for p in rep.prices if p.commodity]
        if rows:
            stmt = insert(Price).values(rows)
            s.execute(stmt.on_conflict_do_update(
                index_elements=["report_date", "commodity_id", "market_id", "price_type", "source"],
                set_={"price": stmt.excluded.price, "unit": stmt.excluded.unit,
                      "source_url": stmt.excluded.source_url,
                      "document_id": stmt.excluded.document_id}))
        if rep.summary:
            st = insert(ReportSummary).values(document_id=doc.id, report_date=d, text=rep.summary)
            s.execute(st.on_conflict_do_update(index_elements=["document_id"],
                                               set_={"text": st.excluded.text}))
    s.commit()
    return doc
