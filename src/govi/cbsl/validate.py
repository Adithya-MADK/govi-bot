"""Sanity checks on a parsed report. Errors (rep.issues) mark the report parse_failed;
warnings are kept but don't block ingestion."""

from govi.cbsl.parsers.base import ParsedReport

# Generous unit-level bounds (Rs). Prices in 2017-2026 stay well inside these.
RANGES = {"kg": (10, 6000), "each": (1, 400), "nut": (5, 600), "litre": (100, 3000)}
REQUIRED_MARKETS = {"Pettah", "Dambulla"}
MIN_ROWS = 25


def validate(rep: ParsedReport) -> ParsedReport:
    if len(rep.prices) < MIN_ROWS:
        rep.issues.append(f"only {len(rep.prices)} price rows (expected >= {MIN_ROWS})")
    seen = {p.market for p in rep.prices}
    for m in sorted(REQUIRED_MARKETS - seen):
        rep.issues.append(f"expected market missing: {m}")
    seen_keys = set()
    for p in rep.prices:
        if p.price <= 0:
            rep.issues.append(f"non-positive price: {p.commodity_raw} {p.market} {p.price}")
        lo, hi = RANGES[p.unit]
        if not lo <= p.price <= hi:
            rep.issues.append(f"price out of range: {p.commodity_raw} {p.market} {p.price}")
        key = (p.commodity_raw, p.market, p.price_type)
        if key in seen_keys:
            rep.issues.append(f"duplicate row: {key}")
        seen_keys.add(key)
    if rep.unmapped_commodities:
        rep.warnings.append(f"unmapped commodities: {sorted(rep.unmapped_commodities)}")
    return rep
