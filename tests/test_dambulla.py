import datetime as dt

import pytest

from govi.dambulla.source import parse_records
from govi.normalise import match_commodity

# every product name Dambulla DEC returned on 2026-12-11 (89 products)
PRODUCTS = """\
Avacado|Banana - Abul|Banana - Ambun|Banana - Kolikuttu|Banana - Sini|Coconut|Gooseberry|
Guava|Indian bael|King Coconut|Mango - Karatha Kolomban|Mango - Malu|Mango- Other|
Mango- TJC|Papaya|Passion|Passion|Peanuts|Pineapple|Red Banana|Soursop|Watermelon|
Woodapple|Athugowa|Curry Leaves|Gotukola|Lettuce|Mukunuwenna|Onion Leaves|Water Spinach|
Kiriala|Kohila|Lotus Roots|Manioc|Potatoes - Import|Potatoes - Nuwaraeliya|Sweet Potato|
Wild -Baby Potato|Corns|Cowpea|Finger Millet|Gram|Green Gram|Sesame|Soya Bean|Tamarind|
Ambarella|Ash Plantain|Beans|Beetroot Cut - Puththalama|Beetroot - Nuwaraeliya|
Big Onion Import|Big Onion Lanka|Bitter Gourd|Brinjal|Butternut Squash|Cabbage|Capsicum|
Cauliflower|Chaw - Chaw|Cooking Melon|Cucumber|Dry Chillies|Eggplant|Garlic|Ginger|
Green Chili|Jackfruit|Lady's Fingers|Leeks|Lime|Nai Miris|Nnolkhol|Nuwaraeliya Carrot|
Plantain Flower|Pumpkin - Big|Pumpkin - Malashian|Raddish|Red Onion Import|
Red Onion- Lanka|Ridge Gourd|Snake Gourd|Thai Eggplant|Thithbatu|Thumbakarawila|Tomato|
Turmeric|Winged Bean|Yard - Long Beans""".replace("\n", "").split("|")


def test_product_list_has_89_entries():
    assert len(PRODUCTS) == 89


@pytest.mark.parametrize("name", sorted(set(PRODUCTS)))
def test_every_dambulla_product_maps(name):
    assert match_commodity(name) is not None, f"unmapped Dambulla product: {name}"


@pytest.mark.parametrize("raw,canon", [
    ("Nuwaraeliya Carrot", "Carrot"), ("Green Chili", "Green Chilli"),
    ("Eggplant", "Brinjal"), ("Potatoes - Nuwaraeliya", "Potato (Local)"),
    ("Potatoes - Import", "Potato (Imported)"), ("Big Onion Import", "Big Onion (Imported)"),
    ("Red Onion- Lanka", "Red Onion (Local)"), ("Papaya", "Papaw"),
    ("Yard - Long Beans", "Long Beans"), ("Nnolkhol", "Knolkhol"), ("Raddish", "Radish"),
    ("Beetroot - Nuwaraeliya", "Beetroot"), ("Beetroot Cut - Puththalama", "Beetroot"),
    ("Pumpkin - Malashian", "Pumpkin"),
])
def test_dambulla_alias_targets(raw, canon):
    assert match_commodity(raw)["name"] == canon


def test_parse_records_skips_incomplete_rows():
    data = [
        {"date": "2026-12-11", "min_price": 500, "max_price": 650,
         "product": {"id": 4, "name": "Beans ", "type": "vegetable"}},
        {"date": "2026-12-11", "min_price": None, "max_price": 10,
         "product": {"id": 5, "name": "X"}},
        {"date": "2026-12-11", "min_price": 1, "max_price": 2, "product": {"name": "no id"}},
    ]
    recs = parse_records(data, dt.date(2026, 12, 11))
    assert [(r.product_id, r.name, r.min_price, r.max_price) for r in recs] == [
        (4, "Beans", 500.0, 650.0)]
