import datetime as dt

from govi.cbsl.parsers.base import ParsedPrice, ParsedReport
from govi.cbsl.validate import validate


def mk(price=100.0, market="Pettah", unit="kg", n=1):
    return [ParsedPrice(f"Item{i}", f"Item{i}", market, "wholesale", unit, price, None, 1, "x")
            for i in range(n)]


def report(prices):
    return ParsedReport("v4_grid", dt.date(2026, 1, 1), prices=prices)


def test_good_report_passes():
    rep = validate(report(mk(n=30) + mk(market="Dambulla", n=1)[:1]
                          + [ParsedPrice("Z", "Z", "Dambulla", "retail", "kg", 90, None, 1, "x")]))
    assert rep.issues == []


def test_too_few_rows_and_missing_market():
    rep = validate(report(mk(n=3)))
    assert any("only 3 price rows" in i for i in rep.issues)
    assert any("Dambulla" in i for i in rep.issues)


def test_negative_and_out_of_range_prices():
    prices = mk(n=30) + [ParsedPrice("A", "A", "Dambulla", "retail", "kg", -5, None, 1, "x"),
                         ParsedPrice("B", "B", "Dambulla", "retail", "kg", 99999, None, 1, "x"),
                         ParsedPrice("E", "E", "Dambulla", "retail", "each", 5000, None, 1, "x")]
    issues = validate(report(prices)).issues
    assert any("non-positive" in i for i in issues)
    assert sum("out of range" in i for i in issues) == 3  # -5 also out of range, plus 2 others


def test_duplicate_rows_flagged():
    p = mk(n=30)
    prices = p + [ParsedPrice("Item0", "Item0", "Pettah", "wholesale", "kg", 100, None, 1, "x"),
                  ParsedPrice("Y", "Y", "Dambulla", "retail", "kg", 90, None, 1, "x")]
    assert any("duplicate" in i for i in validate(report(prices)).issues)


def test_unmapped_commodity_is_a_warning_not_error():
    rep = report(mk(n=30) + [ParsedPrice("Y", "Y", "Dambulla", "retail", "kg", 90, None, 1, "x")])
    rep.unmapped_commodities.add("Dragon Fruit")
    validate(rep)
    assert rep.issues == [] and "Dragon Fruit" in rep.warnings[0]
