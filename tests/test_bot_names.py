"""Crop name matching in Sinhala, Tamil, English and Singlish, and the two bot config files."""

import re
import string
import unicodedata

import pytest

from govi.bot.messages import LANGUAGES
from govi.bot.names import crop_of, default_matcher, load_yaml, normalise

ALIASES, TEXT = load_yaml("crop_aliases.yaml"), load_yaml("bot_text.yaml")
MATCH = default_matcher().match


@pytest.mark.parametrize("typed, crop", [
    ("carrot", "Carrot"), ("Carrots!", "Carrot"), ("කැරට්", "Carrot"), ("கேரட்", "Carrot"),
    ("karat", "Carrot"), ("kerat", "Carrot"),
    ("thakkali", "Tomato"), ("takkali", "Tomato"), ("තක්කාලි", "Tomato"), ("தக்காளி", "Tomato"),
    ("bonchi", "Beans"), ("බෝංචි", "Beans"), ("போஞ்சி", "Beans"),
    ("ala", "Potato"), ("lunu", "Big Onion"), ("luunu", "Big Onion"),
    ("gowa", "Cabbage"), ("goowa", "Cabbage"), ("wambatu", "Brinjal"), ("wambotu", "Brinjal"),
    ("miris", "Green Chilli"), ("pathola", "Snake Gourd"), ("karawila", "Bitter Gourd"),
    ("malu miris", "Capsicum"), ("sweet potato", "Sweet Potato"), ("lokulunu", "Big Onion"),
    ("බ්‍රින්ජල් carrot", "Carrot"),
])
def test_names_in_every_script(typed, crop):
    m = MATCH(typed)
    assert (m.status, m.crop) == ("found", crop)


@pytest.mark.parametrize("typed, crop", [
    ("carrot mila keeyada", "Carrot"), ("ada thakkali mila kochchara", "Tomato"),
    ("heta bonchi koccharada?", "Beans"), ("price of leeks", "Leeks"),
    ("අද කැරට් මිල කීයද", "Carrot"), ("இன்று கேரட் விலை என்ன", "Carrot"),
    ("gowa dambulla", "Cabbage"),
])
def test_filler_and_extra_words_are_ignored(typed, crop):
    m = MATCH(typed)
    assert (m.status, m.crop) == ("found", crop)


@pytest.mark.parametrize("typed, kind", [
    ("imported potato", "Potato (Imported)|"), ("rata ala mila", "Potato (Imported)|"),
    ("welimada ala", "Potato (Local)|Welimada"),
])
def test_words_that_name_one_kind(typed, kind):
    assert MATCH(typed).kind == kind


def test_a_crop_with_kinds_leaves_the_kind_open():
    assert MATCH("potato").kind is None and MATCH("lunu").kind is None


def test_close_spellings_are_suggested():
    assert "Carrot" in MATCH("carrrrot").suggestions
    assert "Tomato" in MATCH("thakkalli").suggestions
    assert "Beans" in MATCH("බෝංචී").suggestions


@pytest.mark.parametrize("typed", ["red onion", "rathu lunu mila", "kekiri", "sudu lunu", "පොල්"])
def test_crops_without_estimates_are_not_guessed(typed):
    assert MATCH(typed).status == "not_modelled"


@pytest.mark.parametrize("typed", ["kolikuttu", "sini kesel mila", "anamalu kesel", "කෝලිකුට්ටු",
                                   "banana kolikuttu", "kolikuttu banana", "கதலி"])
def test_banana_varieties_we_do_not_have_point_to_sour_banana(typed):
    m = MATCH(typed)
    assert (m.status, m.crop) == ("other_banana", "Banana (Sour)")


def test_plain_banana_and_sugar_are_not_other_bananas():
    assert MATCH("kesel").status == "found" and MATCH("ambul kesel").status == "found"
    assert MATCH("seeni").status != "other_banana"


def test_nonsense_is_unknown():
    for typed in ("qzxwv", "mila keeyada", "👍", ""):
        assert MATCH(typed).status == "unknown"


def test_two_crops_in_one_message_are_offered():
    assert set(MATCH("carrot and leeks").suggestions) == {"Carrot", "Leeks"}


def test_zero_width_joiner_and_vowel_signs():
    assert normalise("බ්‍රින්ජල්") == normalise("බ්රින්ජල්")
    assert normalise("කැරට්") == unicodedata.normalize("NFC", "කැරට්")


def test_every_crop_has_names_in_all_three_languages_and_singlish():
    assert set(ALIASES["crops"]) == set(TEXT["crops"])
    for crop, names in TEXT["crops"].items():
        for lang in LANGUAGES:
            assert MATCH(names[lang]).crop == crop, (crop, lang)
        assert any(re.fullmatch(r"[a-z ]+", w) for w in ALIASES["crops"][crop]), crop


def test_no_spelling_means_two_things():
    seen: dict[str, str] = {}
    groups = {**ALIASES["crops"], **ALIASES["not_modelled"],
              "other bananas": ALIASES["other_bananas"]}
    groups.update({c: [*groups[c], *TEXT["crops"][c].values()] for c in TEXT["crops"]})
    for crop, words in groups.items():
        for w in words:
            assert seen.setdefault(normalise(w), crop) == crop, w


def test_no_word_mixes_scripts():
    words = [w for part in ("crops", "types", "not_modelled")
             for group in ALIASES[part].values() for w in group] + ALIASES["other_bananas"]
    words += [v for names in TEXT["crops"].values() for v in names.values()]
    for w in words:
        for token in normalise(w).split():
            scripts = {unicodedata.name(c).split()[0] for c in token
                       if c not in string.digits}
            assert len(scripts) == 1, (w, scripts)


def test_kinds_belong_to_known_crops():
    for kind in [*TEXT["types"], *ALIASES["types"]]:
        assert crop_of(kind.split("|")[0]) in TEXT["crops"]
