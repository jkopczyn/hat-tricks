"""Tests for the name helpers in hat_tricks.store.types."""

from hat_tricks.store.types import name_key, normalize_name, public_name


def test_public_name_falls_back_to_someone() -> None:
    assert public_name("Ada") == "Ada"
    assert public_name("  Ada  ") == "Ada"
    assert public_name("") == "Someone"
    assert public_name("   ") == "Someone"
    assert public_name(None) == "Someone"


def test_normalize_name_collapses_whitespace() -> None:
    assert normalize_name("  Ada   Lovelace ") == "Ada Lovelace"
    assert normalize_name("Ada\t\nLovelace") == "Ada Lovelace"
    assert normalize_name("Ada") == "Ada"
    assert normalize_name("   ") == ""


def test_name_key_ignores_case_and_spacing() -> None:
    assert name_key("  ada   LOVELACE ") == name_key("Ada Lovelace")
    assert name_key("Straße") == name_key("STRASSE")
