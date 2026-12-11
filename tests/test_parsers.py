"""One test block per layout version, using real CBSL PDFs as fixtures.
Expected values were read by hand from the PDFs (see docs/sample_comparison/)."""

import pytest

from tests.conftest import find

F = {
    "v1": ("2017-05-08_old_name.pdf", "2017-05-08"),
    "v2": ("2017-11-30.pdf", "2017-11-30"),
    "v3": ("2019-07-15.pdf", "2019-07-15"),
    "v4a": ("2023-06-12.pdf", "2023-06-12"),
    "v4b": ("2025-08-26.pdf", "2025-08-26"),
    "v4c": ("2026-07-09.pdf", "2026-07-09"),
    "v4d": ("2026-10-01.pdf", "2026-10-01"),
}


def rep_of(parsed, key):
    return parsed(*F[key])


@pytest.mark.parametrize("key,layout", [
    ("v1", "v1_2017_old"), ("v2", "v2_2017_summary"), ("v3", "v3_2019"),
    ("v4a", "v4_grid"), ("v4b", "v4_grid"), ("v4c", "v4_grid"), ("v4d", "v4_grid"),
])
def test_layout_detected_and_valid(parsed, key, layout):
    rep = rep_of(parsed, key)
    assert rep.layout == layout
    assert rep.issues == []
    assert rep.warnings == []  # every commodity name is mapped
    assert len(rep.prices) >= 100


def test_v1_old_2017_values(parsed):
    rep = rep_of(parsed, "v1")
    assert rep.summary is None
    b = find(rep, "Beans", "Pettah", "wholesale")
    assert (b.price, b.prev_price, b.unit) == (133.0, 103.0, "kg")
    assert find(rep, "Beans", "Dambulla", "retail").price == 118.0
    assert find(rep, "Samba", "Marandagahamula", "wholesale").price == 90.0
    assert find(rep, "Coconut Oil", "Pettah", "retail").price == 360.0
    assert find(rep, "Coconut Oil", "Pettah", "retail").unit == "litre"
    # Dambulla does not report imported potatoes -> no Dambulla row
    assert find(rep, "Potato (Imported)", "Dambulla", "wholesale") is None
    # n.a. 'today' values are skipped, other columns of the same row survive
    assert find(rep, "Balaya", "Peliyagoda", "wholesale") is None
    assert find(rep, "Balaya", "Negombo", "wholesale").price == 350.0


def test_v2_2017_values_and_summary(parsed):
    rep = rep_of(parsed, "v2")
    assert find(rep, "Beans", "Pettah", "wholesale").price == 110.0
    assert find(rep, "Beans", "Dambulla", "retail").price == 115.0
    s = find(rep, "Samba", "Pettah", "retail")
    assert (s.price, s.prev_price) == (112.0, 110.0)
    assert find(rep, "Samba", "Marandagahamula", "wholesale").price == 103.0
    assert find(rep, "Kelawalla", "Negombo", "retail").price == 760.0
    assert find(rep, "Thalapath", "Peliyagoda", "wholesale") is None  # n.a.
    assert "Prices of most varieties of vegetables decreased in Pettah" in rep.summary
    assert "adverse weather" in rep.summary


def test_v3_2019_values_and_summary(parsed):
    rep = rep_of(parsed, "v3")
    assert find(rep, "Beans", "Pettah", "wholesale").price == 80.0
    assert find(rep, "Beans", "Dambulla", "retail").price == 125.0
    # rice: wholesale Marandagahamula+Pettah, retail Dambulla+Pettah
    assert find(rep, "Samba", "Marandagahamula", "wholesale").price == 82.0
    assert find(rep, "Samba", "Dambulla", "retail").price == 91.0
    assert find(rep, "Samba", "Pettah", "retail").price == 85.0
    assert find(rep, "Kelawalla", "Negombo", "retail").price == 950.0
    eggs = find(rep, "Egg (White)", "Pettah", "wholesale")
    assert (eggs.price, eggs.unit) == (18.5, "each")  # unit is inside the row label
    assert find(rep, "Coconut", "Dambulla", "retail").unit == "nut"
    assert find(rep, "Apple (Imported)", "Pettah", "retail").unit == "each"
    assert "low supply from Anuradhapura area" in rep.summary
    assert "Imported Dried Chillies increased in Pettah market" in rep.summary


def test_v4_grid_2023(parsed):
    rep = rep_of(parsed, "v4a")
    assert find(rep, "Beans", "Pettah", "wholesale").price == 400.0
    assert find(rep, "Beans", "Dambulla", "retail").price == 405.0
    assert find(rep, "Beans", "Narahenpita", "retail").price == 600.0
    assert find(rep, "Pumpkin", "Pettah", "wholesale").price == 90.0  # '9 0.00' split digits
    assert find(rep, "Pumpkin", "Pettah", "wholesale").prev_price == 90.0
    assert find(rep, "Dried Chilli (Imported)", "Pettah", "wholesale").price == 1000.0
    # Egg: only Pettah + Narahenpita columns, mostly n.a.
    assert find(rep, "Egg (White)", "Narahenpita", "retail") is None
    assert "limited supply from Welimada and Naula areas" in rep.summary
    assert "Nuwara Eliya and Bandarawela/ Nuwara Eliya areas, respectively" in rep.summary


def test_v4_grid_rice_and_fish_column_overrides(parsed):
    """Rice: 2nd wholesale column is Marandagahamula, not Dambulla.
    Fish: wholesale Peliyagoda+Negombo, retail Negombo (+ Narahenpita column)."""
    rep = rep_of(parsed, "v4c")
    assert find(rep, "Samba", "Marandagahamula", "wholesale").price == 244.0
    assert find(rep, "Samba", "Dambulla", "wholesale") is None
    assert find(rep, "Samba", "Dambulla", "retail").price == 240.0
    assert find(rep, "Beans", "Dambulla", "wholesale").price == 225.0  # reset after rice section
    assert find(rep, "Kelawalla", "Peliyagoda", "wholesale").price == 1800.0
    assert find(rep, "Kelawalla", "Negombo", "retail").price == 2200.0
    assert find(rep, "Kelawalla", "Negombo", "wholesale").prev_price == 1580.0


def test_v4_grid_2025_and_2026_values(parsed):
    r25 = rep_of(parsed, "v4b")
    b = find(r25, "Beans", "Pettah", "retail")
    assert (b.price, b.prev_price) == (450.0, 400.0)  # matches chart "Pettah: 400.00 450.00"
    assert find(r25, "Beans", "Dambulla", "retail").price == 430.0
    assert find(r25, "Samba", "Marandagahamula", "wholesale").price == 232.0
    assert find(r25, "Kelawalla", "Negombo", "retail").price == 1980.0
    r26 = rep_of(parsed, "v4d")
    assert find(r26, "Potato (Local)", "Pettah", "retail").price == 343.0
    assert find(r26, "Big Onion (Imported)", "Narahenpita", "retail") is None  # n.a.
    assert find(r26, "Kelawalla", "Peliyagoda", "wholesale").price == 1500.0


def test_v4_summary_mentions_supply_areas(parsed):
    s = rep_of(parsed, "v4c").summary
    assert "Thambuththegama and Nuwera Eliya areas" in s  # spelling kept as published
    assert "Nuwara Eliya and Bandarawela areas" in s
    s25 = rep_of(parsed, "v4b").summary
    assert "Welimada and Thambuttegama areas" in s25
    assert "Sooriyawewa and Kalpitiya/ Galewela areas" in s25  # letter-spaced line rebuilt


def test_header_of_every_sample_has_both_price_types(parsed):
    for key in F:
        rep = rep_of(parsed, key)
        assert {"wholesale", "retail"} <= {p.price_type for p in rep.prices}


def test_v4_fish_retail_columns_2026_07_09(parsed):
    """Verified against the PDF: in the fish section the retail columns are
    Pettah (blank/grey), Negombo (4th column) and Narahenpita (5th column)."""
    rep = rep_of(parsed, "v4c")
    k = find(rep, "Kelawalla", "Negombo", "retail")
    assert (k.price, k.prev_price) == (2200.0, 2160.0)
    n = find(rep, "Kelawalla", "Narahenpita", "retail")
    assert (n.price, n.prev_price) == (3200.0, 3200.0)
    assert find(rep, "Kelawalla", "Pettah", "retail") is None
    assert find(rep, "Kelawalla", "Dambulla", "retail") is None  # column is Negombo, not Dambulla
    # wholesale: Peliyagoda + Negombo
    assert find(rep, "Kelawalla", "Peliyagoda", "wholesale").price == 1800.0
    assert find(rep, "Kelawalla", "Negombo", "wholesale").price == 1450.0
    # no fish row anywhere lands on Pettah or Dambulla
    fish = {"Kelawalla", "Thalapath", "Balaya", "Paraw", "Salaya", "Hurulla", "Linna"}
    for p in rep.prices:
        if p.commodity in fish:
            assert p.market in {"Peliyagoda", "Negombo", "Narahenpita"}, p
    # Balaya: Negombo retail 1,200 (prev n.a.), Narahenpita retail 1,560
    assert find(rep, "Balaya", "Negombo", "retail").price == 1200.0
    assert find(rep, "Balaya", "Narahenpita", "retail").price == 1560.0


@pytest.mark.parametrize("key", ["v4a", "v4b", "v4c", "v4d"])
def test_v4_fish_never_on_pettah_or_dambulla(parsed, key):
    fish = {"Kelawalla", "Thalapath", "Balaya", "Paraw", "Salaya", "Hurulla", "Linna"}
    for p in rep_of(parsed, key).prices:
        if p.commodity in fish:
            assert p.market in {"Peliyagoda", "Negombo", "Narahenpita"}, p
