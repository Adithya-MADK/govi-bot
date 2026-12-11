import pytest

from govi.normalise import match_commodity, match_market, name_key


@pytest.mark.parametrize("raw,canon", [
    ("Beans", "Beans"), ("Beans (Green)", "Beans"), ("beans", "Beans"),
    ("Tomatoes", "Tomato"), ("Tomato", "Tomato"),
    ("Snake gourd", "Snake Gourd"), ("Snake Gourd", "Snake Gourd"),
    ("Red-Onions (lmp)", "Red Onion (Imported)"),   # CBSL typo 'lmp'
    ("Red Onion (Imp)", "Red Onion (Imported)"),
    ("Red-Onions (local)", "Red Onion (Local)"),
    ("Big-Onions (Imp)", "Big Onion (Imported)"),
    ("Potatoes (local)", "Potato (Local)"), ("Potato (Local)", "Potato (Local)"),
    ("Dried Chillies (Imp)", "Dried Chilli (Imported)"),
    ("Coconut (Avg.)", "Coconut"), ("Coconut oil", "Coconut Oil"),
    ("Kekulu White", "Kekulu (White)"), ("Kekulu (White) (Imp)", "Kekulu (White) (Imported)"),
    ("Sprats", "Sprat (Imported)"), ("Katta", "Katta (Imported)"),
])
def test_commodity_aliases(raw, canon):
    assert match_commodity(raw)["name"] == canon


def test_unknown_commodity_is_none():
    assert match_commodity("Dragon Fruit") is None


@pytest.mark.parametrize("raw,canon", [
    ("Pettah", "Pettah"), ("pettah", "Pettah"), ("Maradagahamula", "Marandagahamula"),
    ("Dambulla DEC", "Dambulla"), ("Peliyagoda Fish Market", "Peliyagoda"),
])
def test_market_aliases(raw, canon):
    assert match_market(raw)["name"] == canon


def test_name_key():
    assert name_key("Red-Onions (lmp)") == "red onions imp"
    assert name_key("  Beans  (Green) ") == "beans green"
