import re

from app.companies.exceptions import InvalidIdentifier

_NIP_WEIGHTS = (6, 5, 7, 2, 3, 4, 5, 6, 7)
_REGON9_WEIGHTS = (8, 9, 2, 3, 4, 5, 6, 7)
_REGON14_WEIGHTS = (2, 4, 8, 5, 0, 9, 7, 3, 6, 1, 2, 4, 8)


def _weighted_sum_mod_11(digits: str, weights: tuple[int, ...]) -> int:
    return sum(int(d) * w for d, w in zip(digits, weights)) % 11


def is_valid_nip(value: str) -> bool:
    if not re.fullmatch(r"[0-9]{10}", value):
        return False
    check = _weighted_sum_mod_11(value[:9], _NIP_WEIGHTS)
    # reszta 10 oznacza, ze taki NIP nie istnieje
    return check != 10 and check == int(value[9])


def is_valid_regon(value: str) -> bool:
    if re.fullmatch(r"[0-9]{9}", value):
        check = _weighted_sum_mod_11(value[:8], _REGON9_WEIGHTS) % 10
        return check == int(value[8])
    if re.fullmatch(r"[0-9]{14}", value):
        if not is_valid_regon(value[:9]):
            return False
        check = _weighted_sum_mod_11(value[:13], _REGON14_WEIGHTS) % 10
        return check == int(value[13])
    return False


def parse_identifier(raw: str) -> tuple[str, str]:
    """Zwraca ('nip' | 'regon', same cyfry) albo rzuca InvalidIdentifier."""
    value = re.sub(r"[\s-]", "", raw or "").upper()
    if value.startswith("PL"):
        value = value[2:]
    if is_valid_nip(value):
        return "nip", value
    if is_valid_regon(value):
        return "regon", value
    raise InvalidIdentifier(raw)
