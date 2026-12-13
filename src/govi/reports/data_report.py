import datetime as dt

from sqlalchemy import text
from sqlalchemy.orm import Session


def build(s: Session, start: dt.date | None = None, end: dt.date | None = None) -> str:
    out = []

    def q(sql, **p):
        return s.execute(text(sql), p).all()

    out.append("## Price rows per year")
    for y, n, d in q("select extract(year from report_date)::int, count(*), "
                     "count(distinct report_date) from prices group by 1 order by 1"):
        out.append(f"  {y}: {n:>7} rows, {d} report days")

    out.append("\n## Source documents by status")
    for st, n in q("select status, count(*) from source_documents group by 1 order by 1"):
        out.append(f"  {st}: {n}")

    out.append("\n## Missing trading days (weekdays with no usable report and not confirmed 404)")
    rows = q("""
        select g::date from generate_series(
            coalesce(cast(:s as date), (select min(report_date) from source_documents where source = 'cbsl')),
            coalesce(cast(:e as date), (select max(report_date) from source_documents where source = 'cbsl')),
            interval '1 day') g
        where extract(isodow from g) < 6
          and not exists (select 1 from source_documents d where d.report_date = g::date
                          and d.source = 'cbsl' and d.status in ('ok','not_found'))
        order by 1""", s=start, e=end)
    out.append(f"  {len(rows)} days" + (": " + ", ".join(str(r[0]) for r in rows[:40])
                                         + (" ..." if len(rows) > 40 else "") if rows else ""))

    out.append("\n## Coverage per commodity (days with a price / first / last)")
    for n, d, a, b in q("select c.canonical_name, count(distinct p.report_date), min(p.report_date),"
                        " max(p.report_date) from prices p join commodities c on c.id=p.commodity_id"
                        " group by 1 order by 2 desc"):
        out.append(f"  {n:<28} {d:>5} days  {a} -> {b}")

    out.append("\n## Coverage per market and price type")
    for n, t, r, d in q("select m.name, p.price_type, count(*), count(distinct p.report_date) "
                        "from prices p join markets m on m.id=p.market_id group by 1,2 order by 1,2"):
        out.append(f"  {n:<16} {t:<9} {r:>7} rows, {d} days")

    out.append("\n## Parse failures / fetch errors")
    rows = q("select report_date, status, coalesce(error,'') from source_documents "
             "where status in ('parse_failed','fetch_error') order by 1")
    out.append(f"  {len(rows)} documents")
    for d, st, e in rows[:30]:
        out.append(f"  {d} {st}: {e[:140]}")

    out.append("\n## Unmapped names (add to config/commodities.yaml)")
    for k, n, c in q("select kind, raw_name, occurrences from unmapped_names order by 3 desc"):
        out.append(f"  [{k}] {n} x{c}")

    out.append("\n## Other sources")
    out.append("  weather_daily rows: %d" % q("select count(*) from weather_daily")[0][0])
    out.append("  dambulla_snapshots rows: %d (days: %d)" % tuple(
        q("select count(*), count(distinct snapshot_date) from dambulla_snapshots")[0]))
    out.append("\n## HARTI weekly price ranges per year")
    for y, t, n, w in q("select extract(year from period_start)::int, price_type, count(*), "
                        "count(distinct period_start) from range_prices group by 1,2 order by 1,2"):
        out.append(f"  {y} {t:<9} {n:>7} rows, {w} weeks")
    return "\n".join(out)
