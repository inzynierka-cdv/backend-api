"""Czyste funkcje zamieniajace odpowiedzi rejestrow na wspolny, plaski format.

Nie importuja zadnych bibliotek zewnetrznych, wiec latwo je testowac.
Celowo NIE przekazujemy pol osobowych (PESEL, reprezentanci, wspolnicy).
"""


def _dig(data, *path, default=None):
    for key in path:
        if not isinstance(data, dict):
            return default
        data = data.get(key)
        if data is None:
            return default
    return data


def _format_address(street, house, apartment, postal_code, city) -> str | None:
    line1 = " ".join(part for part in (street, house) if part)
    if line1 and apartment:
        line1 = f"{line1}/{apartment}"
    line2 = " ".join(part for part in (postal_code, city) if part)
    return ", ".join(part for part in (line1, line2) if part) or None


def map_whitelist_subject(subject: dict) -> dict:
    address_text = subject.get("workingAddress") or subject.get("residenceAddress")
    return {
        "name": subject.get("name"),
        "nip": subject.get("nip"),
        "regon": subject.get("regon"),
        "krs": subject.get("krs"),
        "vat_status": subject.get("statusVat"),
        "address_formatted": address_text,
    }


def _map_pkd(extract: dict) -> list[dict]:
    activities = _dig(extract, "odpis", "dane", "dzial3", "przedmiotDzialalnosci", default={})
    if not isinstance(activities, dict):
        return []

    result = []
    sections = (
        ("przedmiotPrzewazajacejDzialalnosci", True),
        ("przedmiotPozostalejDzialalnosci", False),
    )
    for key, primary in sections:
        for item in activities.get(key) or []:
            if not isinstance(item, dict):
                continue
            code = ".".join(
                part
                for part in (item.get("kodDzial"), item.get("kodKlasa"), item.get("kodPodklasa"))
                if part
            )
            if code:
                result.append(
                    {"code": code, "description": item.get("opis"), "primary": primary}
                )
    return result


def map_krs_extract(extract: dict) -> dict:
    dzial1 = _dig(extract, "odpis", "dane", "dzial1", default={})
    address = _dig(dzial1, "siedzibaIAdres", "adres", default={})
    if not isinstance(address, dict):
        address = {}

    street = address.get("ulica")
    house = address.get("nrDomu")
    apartment = address.get("nrLokalu")
    postal_code = address.get("kodPocztowy")
    city = address.get("miejscowosc")

    return {
        "name": _dig(dzial1, "danePodmiotu", "nazwa"),
        "legal_form": _dig(dzial1, "danePodmiotu", "formaPrawna"),
        "nip": _dig(dzial1, "danePodmiotu", "identyfikatory", "nip"),
        "regon": _dig(dzial1, "danePodmiotu", "identyfikatory", "regon"),
        "address": {
            "street": street,
            "house_number": house,
            "apartment_number": apartment,
            "postal_code": postal_code,
            "city": city,
            "formatted": _format_address(street, house, apartment, postal_code, city),
        },
        "pkd": _map_pkd(extract),
    }


def merge_company(whitelist: dict, krs: dict | None) -> dict:
    """Laczy dane: KRS ma pierwszenstwo dla nazwy i adresu, biala lista dla statusu VAT."""
    krs = krs or {}
    address = krs.get("address")
    if not address or not address.get("formatted"):
        text = whitelist.get("address_formatted")
        address = {"formatted": text} if text else None

    return {
        "name": krs.get("name") or whitelist.get("name"),
        "nip": whitelist.get("nip") or krs.get("nip"),
        "regon": whitelist.get("regon") or krs.get("regon"),
        "krs": whitelist.get("krs"),
        "legal_form": krs.get("legal_form"),
        "vat_status": whitelist.get("vat_status"),
        "address": address,
        "pkd": krs.get("pkd") or [],
    }
