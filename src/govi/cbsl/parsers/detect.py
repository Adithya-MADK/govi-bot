import pdfplumber

from govi.cbsl.parsers.layouts import V32019, V1Old2017, V2Summary2017, V4Grid

PARSERS = {p.layout: p for p in (V1Old2017, V2Summary2017, V32019, V4Grid)}


def detect_layout(path) -> str:
    with pdfplumber.open(path) as pdf:
        text = "\n".join((p.extract_text() or "") for p in pdf.pages[:3])
    if "V E G E T A B L E S" in text:
        return "v4_grid"
    if "Previous Week" in text:
        return "v3_2019"
    if "Summary of Price" in text:
        return "v2_2017_summary"
    if "Previous" in text and "Average" in text:
        return "v1_2017_old"
    raise ValueError("unknown CBSL layout")


def parse_report(path, report_date):
    layout = detect_layout(path)
    rep = PARSERS[layout]().parse(path, report_date)
    from govi.cbsl.validate import validate
    validate(rep)
    return rep
