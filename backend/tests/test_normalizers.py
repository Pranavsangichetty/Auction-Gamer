"""Unit tests for money conversion, name matching and the auction-list row grammar.

Parser fixtures use obviously fictional names; they test the grammar, not historical data.
"""

from datetime import date

import pytest

from app.data_import.normalizers.money import (
    MoneyError,
    crore_to_paise,
    lakh_to_paise,
    paise_to_crore_text,
    parse_crore_display,
)
from app.data_import.normalizers.names import (
    is_possible_same_person,
    normalize_name,
    strip_trade_marker,
)
from app.data_import.parsers.auction_list_pdf import parse_line


def test_money_is_exact_integer_paise():
    assert lakh_to_paise("30") == 300_000_000
    assert crore_to_paise("2") == 2_000_000_000
    assert crore_to_paise("25.2") == 25_200_000_000
    assert crore_to_paise("237.55") == 237_550_000_000
    assert parse_crore_display("₹0.35 Cr") == 350_000_000
    assert paise_to_crore_text(2_400_000_000) == "2.4"
    # 0.1 + 0.2 style float drift cannot happen: sums stay exact.
    assert sum(crore_to_paise(x) for x in ["0.1", "0.2"]) == crore_to_paise("0.3")


@pytest.mark.parametrize("bad", ["abc", "-1", "0.00000000001", ""])
def test_money_rejects_invalid_or_fractional_paise(bad):
    with pytest.raises(MoneyError):
        crore_to_paise(bad)


def test_large_purse_exceeds_32_bit():
    assert crore_to_paise("125") > 2**31 - 1


def test_name_normalisation():
    assert normalize_name("  Jake  Fraser-McGurk ") == "jake fraser mcgurk"
    assert normalize_name("K.S. Bharat") == "k s bharat"
    assert strip_trade_marker("Sanju Samson (T)") == ("Sanju Samson", True)
    assert strip_trade_marker("Donovan Ferreira(T)") == ("Donovan Ferreira", True)
    assert strip_trade_marker("Virat Kohli") == ("Virat Kohli", False)


def test_similarity_flags_variants_but_not_unrelated_names():
    assert is_possible_same_person("Chetan Sakariya", "Chetan Sarkariya")[0]
    assert is_possible_same_person("Bevan John Jacobs", "Bevon-John Jacobs")[0]
    assert not is_possible_same_person("Virat Kohli", "Rohit Sharma")[0]


def test_auction_list_grammar_handles_fused_cells():
    row = parse_line(
        "7 2 AL1 Testa Fictional New Zealand 01/02/199927 ALL-ROUNDER RHBRIGHT ARM Fast "
        "Medium 3 4 5 MI 2 Capped 150 Fictional"
    )
    assert row.full_name == "Testa Fictional"
    assert row.first_name == "Testa" and row.surname == "Fictional"
    assert row.country == "New Zealand" and row.state_association is None
    assert row.date_of_birth == date(1999, 2, 1)
    assert row.primary_role == "ALL_ROUNDER"
    assert row.batting_style == "RHB"
    assert row.bowling_style == "RIGHT ARM Fast Medium"
    assert row.previous_team_code == "MI"
    assert row.capped_status == "CAPPED" and row.reserve_price_lakh == 150


def test_auction_list_grammar_indian_state_and_set_code_fusion():
    row = parse_line(
        "9 19 UFA2Example Person India ABCA 10/07/1999 26 BOWLER LHB Uncapped 30 Person"
    )
    assert row.full_name == "Example Person"
    assert row.state_association == "ABCA"
    assert row.capped_status == "UNCAPPED"
    assert row.bowling_style is None and row.previous_team_code is None


def test_auction_list_grammar_rejects_unknown_country():
    with pytest.raises(ValueError):
        parse_line("1 1 BA1 No Body Atlantis 01/01/2000 25 BATTER RHB Capped 200 Body")
