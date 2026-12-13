import datetime as dt

from govi.cbsl.parsers.base import W
from govi.harti.daily import (
    DailyReport,
    column_date,
    header_markets,
    parse_minmax,
    parse_table,
)
from govi.harti.listing import name_date, parse_weekly_listing
from govi.harti.weekly import (
    WeeklyReport,
    header_columns,
    parse_farmgate_column,
    parse_grid,
    parse_week_dates,
    split_row,
    table_type,
)


def line(*words, top=0.0):
    """Words as ('text', x0); plain strings are placed 60pt apart."""
    out = []
    for i, w in enumerate(words):
        text, x = w if isinstance(w, tuple) else (w, i * 60)
        out.append(W(text, x, x + 40, top))
    return out


def test_week_dates():
    assert parse_week_dates("Week 47: 20 - 26 Nov 2026") == (
        dt.date(2026, 11, 20), dt.date(2026, 11, 26))
    assert parse_week_dates("Week 01: 31 December 2021 - 06 January 2022") == (
        dt.date(2021, 12, 31), dt.date(2022, 1, 6))
    assert parse_week_dates("Week 44: 30 Oct - Nov 05 2026") == (
        dt.date(2026, 10, 30), dt.date(2026, 11, 5))
    assert parse_week_dates("Table 06 (Contd.)") is None


def test_table_type_comes_from_wording_not_number():
    # 2015: "Table 06" is retail; from mid-2017 "Table 06" is wholesale
    assert table_type(":Selected Markets : Retail Prices of Vegetables (Rs/Kg)") == "retail"
    assert table_type(": Selected Markets: Wholesale Price of Vegetables(Rs/Kg)") == "wholesale"
    assert table_type(" - Farmgate\\Producer Prices of Food Commodities") == "farmgate"
    assert table_type(": Colombo: Wholesale Prices (Rs/kg)") is None


def test_header_prefers_longest_name():
    assert header_columns("Locations Butter Beans Green Beans Carrot Knol Khol") == [
        "Butter Beans", "Green Beans", "Carrot", "Knol Khol"]


def test_split_row_cell_styles():
    label, cells = split_row(line("15", "Meegoda", "(DEC)", "−", "100.00−", "120.00",
                                  "1100.00−1150.00", "200.00", "240.00", "######−1200.00"))
    assert label == "Meegoda (DEC)"
    assert [(lo, hi) for _, lo, hi in cells] == [
        (None, None), (100.0, 120.0), (1100.0, 1150.0), (200.0, 240.0), (None, 1200.0)]


def test_grid_keeps_columns_when_a_cell_is_blank():
    rep = WeeklyReport()
    header = line("Locations", "Carrot", "Leeks", "Tomato")
    full = line(("Kandy", 0), ("100.00−", 100), ("120.00", 130), ("200.00−", 200),
                ("220.00", 230), ("300.00−", 300), ("320.00", 330))
    blank_leeks = line(("Dambulla", 0), ("(DEC)", 45), ("90.00−", 101), ("95.00", 131),
                       ("280.00−", 299), ("290.00", 329))
    parse_grid([header, full, blank_leeks], "wholesale", rep)
    got = {(p.market, p.commodity): (p.low, p.high) for p in rep.prices}
    assert got[("Kandy", "Leeks")] == (200, 220)
    assert got[("Dambulla", "Tomato")] == (280, 290)
    assert ("Dambulla", "Leeks") not in got


def test_farmgate_column():
    rep = WeeklyReport()
    parse_farmgate_column([
        line("Carrot"),
        line("N'Eliya", "560.00−", "580.00", "571.00"),
        line("Welimada", "−"),
        line("Short", "Grain"),
        line("Ampara", "110.00−", "115.00", "113.00"),
    ], rep)
    assert [(p.market, p.commodity, p.price_type, p.low, p.high) for p in rep.prices] == [
        ("Nuwara Eliya", "Carrot", "farmgate", 560, 580)]


def test_listing_takes_english_links_and_ignores_comments():
    page = """<tr><td>2026-11-20</td><td>2026-11-26</td>
    <td><a href="assets/pdf/food_price/weekly/eng/2026/Final English Bulletin - week 47.pdf">
    x</a></td>
    <td><a href="assets/pdf/food_price/weekly/sin/2026/s.pdf">x</a></td></tr>
    <!-- <tr><td></td><td></td><td><a href="assets/pdf/food_price/weekly/eng/2026/old.pdf">x</a>
    </td></tr> -->"""
    (b,) = parse_weekly_listing(page)
    assert b.start == dt.date(2026, 11, 20)
    assert b.url.endswith("Final%20English%20Bulletin%20-%20week%2047.pdf")
    assert b.cache_name == "2026/Final English Bulletin - week 47.pdf"


def test_daily_header_splits_glued_names_and_rejects_unknown_ones():
    assert header_markets("Variety Petha Kandy NorochcholeThambuththegamaKappetipola") == [
        "Pettah", "Kandy", "Norochchole", "Thambuththegama", "Keppetipola"]
    assert header_markets("Variety Pettah Atlantis") is None


def test_daily_table_uses_column_dates_and_keeps_varieties_apart():
    rep = DailyReport()
    parse_table([
        line("13.12.2026", "12.12.2026"),
        line("Variety", "Kandy", "Meegoda"),
        line(("Cabbage", 0), ("(N'Eliya)", 45), ("100-", 100), ("120", 130), ("90-", 200),
             ("95", 230)),
        line(("Cabbage", 0), ("(Kandy)", 45), ("-", 115), ("80-", 200), ("85", 230)),
        line(("Eggplant", 0), ("60-", 100), ("70", 130), ("-", 215)),
    ], dt.date(2026, 12, 13), rep)
    got = {(p.market, p.commodity, p.variety): (p.date.day, p.low) for p in rep.prices}
    assert got == {
        ("Kandy", "Cabbage", "N'Eliya"): (13, 100), ("Meegoda", "Cabbage", "N'Eliya"): (12, 90),
        ("Meegoda", "Cabbage", "Kandy"): (12, 80), ("Kandy", "Elabatu", ""): (13, 60)}


def test_daily_minmax_layout_dates_night_markets_and_fixes_a_wrong_file_year():
    rep = DailyReport()
    assert parse_minmax([
        line("Vegetable wholesale price in main markets on 01/01/2023 (Rs./kg)"),
        line(("Serial", 0), ("Item", 30), ("Kandy", 100), ("Meegoda*", 200)),
        line(("Min", 100), ("Max", 140), ("Min", 180), ("Max", 220)),
        line(("1", 0), ("Beet", 10), ("up", 30), ("country", 45), ("300", 100), ("330", 140),
             ("280", 180), ("290", 220)),
        line(("2", 0), ("Lime", 10), ("100", 180), ("120", 220)),
        line(("3", 0), ("Potato", 10), ("(Nuwara", 40), ("Eliya)", 95), ("420", 180), ("430", 220)),
        line("*Meegoda market functions at night and prices are previous day night (31/12/2022)"),
    ], dt.date(2022, 1, 1), rep)
    got = {(p.market, p.commodity, p.variety): (p.date, p.low, p.high) for p in rep.prices}
    assert got == {
        ("Kandy", "Beetroot", "N'Eliya"): (dt.date(2023, 1, 1), 300, 330),
        ("Meegoda", "Beetroot", "N'Eliya"): (dt.date(2022, 12, 31), 280, 290),
        ("Meegoda", "Lime", ""): (dt.date(2022, 12, 31), 100, 120),
        ("Meegoda", "Potato (Local)", "N'Eliya"): (dt.date(2022, 12, 31), 420, 430)}


def test_daily_column_date_repairs_stale_year_and_swapped_day_month():
    assert column_date(dt.date(2017, 1, 1), dt.date(2018, 1, 2)) == dt.date(2018, 1, 1)
    assert column_date(dt.date(2017, 12, 31), dt.date(2018, 1, 2)) == dt.date(2017, 12, 31)
    assert column_date(dt.date(2016, 12, 31), dt.date(2018, 1, 2)) == dt.date(2017, 12, 31)
    assert column_date(dt.date(2015, 5, 10), dt.date(2015, 10, 6)) == dt.date(2015, 10, 5)
    assert column_date(dt.date(2015, 7, 2), dt.date(2015, 7, 1)) is None


def test_daily_bulletin_date_from_file_name():
    assert name_date("daily_29-06-2015.pdf") == dt.date(2015, 6, 29)
    assert name_date("Vegetables Wholesale Prices (2026.12.06).pdf") == dt.date(2026, 12, 6)
    assert name_date("notes.pdf") is None
