"""Side-by-side check: the raw numbers printed in the PDF vs what the parser stored."""

from collections import defaultdict
from pathlib import Path

from govi.cbsl.parsers.detect import parse_report

SHORT = {"Pettah": "Pet", "Dambulla": "Dam", "Narahenpita": "Nar", "Marandagahamula": "Mar",
         "Peliyagoda": "Pel", "Negombo": "Neg"}


def comparison_markdown(pdf: Path, report_date) -> str:
    rep = parse_report(pdf, report_date)
    by_line: dict[tuple, list] = defaultdict(list)
    order = []
    for p in rep.prices:
        k = (p.page, p.raw_line)
        if k not in by_line:
            order.append(k)
        by_line[k].append(p)
    out = [f"# {pdf.name}", "",
           f"layout `{rep.layout}`, {len(rep.prices)} rows, issues: {rep.issues or 'none'}, "
           f"warnings: {rep.warnings or 'none'}", "",
           "Raw = the numbers on the PDF line, left to right (previous, today per column pair). "
           "Parsed = `market/type: today (previous)` as stored.", "",
           "| p | Raw PDF line | Parsed (market/type: today (prev)) | commodity |",
           "|---|---|---|---|"]
    for k in order:
        ps = by_line[k]
        parsed = "; ".join(
            f"{SHORT[p.market]}/{p.price_type[0].upper()}: {p.price:g}"
            f" ({'-' if p.prev_price is None else format(p.prev_price, 'g')})" for p in ps)
        out.append(f"| {k[0]} | {k[1]} | {parsed} | {ps[0].commodity} [{ps[0].unit}] |")
    if rep.summary:
        out += ["", "## Summary text", "", rep.summary]
    return "\n".join(out) + "\n"
