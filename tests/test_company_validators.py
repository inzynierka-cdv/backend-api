import pytest

from app.companies.exceptions import InvalidIdentifier
from app.companies.validators import is_valid_nip, is_valid_regon, parse_identifier


def test_valid_nip():
    assert is_valid_nip("7740001454")
    assert is_valid_nip("5261040828")


def test_invalid_nip_checksum():
    assert not is_valid_nip("7740001455")


def test_nip_wrong_length_or_chars():
    assert not is_valid_nip("774000145")
    assert not is_valid_nip("77400014AB")


def test_valid_regon9():
    assert is_valid_regon("610188201")


def test_valid_regon14():
    assert is_valid_regon("61018820100003")


def test_invalid_regon():
    assert not is_valid_regon("610188202")
    assert not is_valid_regon("61018820100004")


def test_parse_identifier_strips_formatting():
    assert parse_identifier("PL 774-000-14-54") == ("nip", "7740001454")


def test_parse_identifier_regon():
    assert parse_identifier("610188201") == ("regon", "610188201")


def test_parse_identifier_invalid():
    with pytest.raises(InvalidIdentifier):
        parse_identifier("1234567890")
