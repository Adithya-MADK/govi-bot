"""One parser class per CBSL layout version.

v1_2017_old     table starts on page 1, "Previous 5 Days Average" + dated "today" column,
                one market label spans a wholesale+retail pair. No summary text.
v2_2017_summary summary page first, then tables with "Previous 5 Days / Today".
v3_2019         summary page, "Previous Week / Today", units in a sub-header line.
v4_grid         2023+: fixed 5-column grid (Pettah/Dambulla W; Pettah/Dambulla/Narahenpita R)
                with per-section market overrides (rice: Marandagahamula, fish: Peliyagoda...).
"""

import re

from govi.cbsl.parsers.base import TableParser, line_text, page_lines

SUMMARY_START = re.compile(r"Summary of Price", re.I)
SUMMARY_END = re.compile(r"^(Statistics Department|Central Bank|\d+ ?Price developments|"
                         r"1 The above mentioned|Price \(Rs)", re.I)


def _clean(lines: list[str]) -> str | None:
    out = []
    for t in lines:
        t = t.strip().lstrip("○•").strip()
        if t:
            out.append(t)
    text = "\n".join(out)
    return text or None


class _SingleColumnSummary(TableParser):
    """v2/v3: the summary is plain text on page 1."""

    def extract_summary(self, pdf):
        lines = [line_text(ln) for ln in page_lines(pdf.pages[0])]
        try:
            start = next(i for i, t in enumerate(lines) if SUMMARY_START.search(t))
        except StopIteration:
            return None
        body = []
        for t in lines[start + 1:]:
            if SUMMARY_END.match(t.strip()):
                break
            body.append(t)
        return _clean(body)


class V1Old2017(TableParser):
    layout = "v1_2017_old"

    def extract_summary(self, pdf):
        return None  # these early reports have tables only


class V2Summary2017(_SingleColumnSummary):
    layout = "v2_2017_summary"


class V32019(_SingleColumnSummary):
    layout = "v3_2019"


class V4Grid(TableParser):
    layout = "v4_grid"
    grid = True

    def extract_summary(self, pdf):
        """Text sits in a left column beside charts. Rebuild lines from upright characters
        (word extraction splits letter-by-letter on some justified lines)."""
        page = pdf.pages[0]
        limit = page.width * 0.395
        chars = [c for c in page.chars if c.get("upright", True)]
        rows: list[list[dict]] = []
        for c in sorted(chars, key=lambda c: (c["top"], c["x0"])):
            if rows and abs(c["top"] - rows[-1][0]["top"]) <= 3:
                rows[-1].append(c)
            else:
                rows.append([c])
        kept: list[str] = []
        started = False
        for row in rows:
            row.sort(key=lambda c: c["x0"])
            full = _chars_to_text(row)
            if SUMMARY_START.search(full):
                started = True
                continue
            if not started:
                continue
            if full.startswith("1 The above mentioned"):
                break
            left = _chars_to_text([c for c in row if c["x0"] < limit])
            # chart axis numbers / labels in the strip are not text
            if left and not re.fullmatch(r"[\d,.\s]+|[pq]|Rs\./kg|Price \(Rs\./kg\)", left):
                kept.append(left)
        text = re.sub(r"\s+", " ", " ".join(kept))
        paras = re.split(r"(?<=[.])\s+(?=(?:Wholesale |Retail )?Price of )", text)
        paras = [p.strip() for p in paras if p.strip()]
        return "\n".join(paras) or None


def _chars_to_text(row: list[dict]) -> str:
    out, prev = [], None
    for c in row:
        if prev is not None and c["x0"] - prev["x1"] > 1.8 and out and out[-1] != " ":
            out.append(" ")
        out.append(c["text"])
        prev = c
    return re.sub(r"\s+", " ", "".join(out)).strip()
