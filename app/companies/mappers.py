import re

_COMPACT_PKD = re.compile(r"^(\d{2})(\d{2})([A-Z])$")
_STREET_PREFIX = re.compile(r"^ul\.?\s+", re.IGNORECASE)


def _dig(data, *path, default=None):
    for key in path:
        if not isinstance(data, dict):
            return default
        data = data.get(key)
        if data is None:
            return default
    return data


def _normalize_voivodeship(value) -> str | None:
    """KRS zwraca wielkimi literami (np. MAZOWIECKIE), zwracamy male litery."""
    if not isinstance(value, str):
        return None
    return value.strip().lower() or None


def _normalize_postal_code(value) -> str | None:
    """CEIDG czasem podaje pięć cyfr bez kreski (15333). Formularz chce 15-333."""
    if not isinstance(value, str):
        return None
    digits = re.sub(r"\D", "", value)
    if len(digits) == 5:
        return f"{digits[:2]}-{digits[2:]}"
    text = value.strip()
    return text or None


def _name(value) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _terc(value) -> str | None:
    """TERC code of a municipality with its kind (7 digits), as CEIDG gives it; anything else is dropped."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if re.fullmatch(r"\d{7}", text) else None


def _started_on(value) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()[:10]
    return text if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else None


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

    # wojewodztwo jest w danych siedziby, a nie w samym adresie
    seat = _dig(dzial1, "siedzibaIAdres", "siedziba", default={})
    if not isinstance(seat, dict):
        seat = {}
    voivodeship = _normalize_voivodeship(seat.get("wojewodztwo"))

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
            "voivodeship": voivodeship,
            # Names only: KRS gives no TERYT code; the form looks the municipality up in the loader's TERYT
            "county": _name(seat.get("powiat")),
            "municipality": _name(seat.get("gmina")),
            "formatted": _format_address(street, house, apartment, postal_code, city),
        },
        "pkd": _map_pkd(extract),
    }


def _normalize_pkd_code(code) -> str:
    """CEIDG podaje czasem kod bez kropek (6201Z), KRS z kropkami (62.01.Z)."""
    text = str(code).strip().upper()
    match = _COMPACT_PKD.match(text)
    return f"{match[1]}.{match[2]}.{match[3]}" if match else text


def _map_ceidg_pkd(firm: dict) -> list[dict]:
    result = []
    seen = set()

    def add(item, primary):
        if isinstance(item, dict):
            code, description = item.get("kod"), item.get("nazwa") or item.get("opis")
        else:
            code, description = item, None
        if not code:
            return
        code = _normalize_pkd_code(code)
        if code in seen:
            return
        seen.add(code)
        result.append({"code": code, "description": description, "primary": primary})

    main = firm.get("pkdGlowny")
    if main:
        add(main, True)
    others = firm.get("pkd")
    for item in others if isinstance(others, list) else []:
        add(item, False)
    return result


def map_ceidg_firm(firm: dict) -> dict:
    """Wpis z CEIDG (jednoosobowa dzialalnosc) do wspolnego formatu."""
    owner = firm.get("wlasciciel")
    owner = owner if isinstance(owner, dict) else {}
    raw_address = firm.get("adresDzialalnosci")
    raw_address = raw_address if isinstance(raw_address, dict) else {}

    street = raw_address.get("ulica")
    if isinstance(street, str):
        street = _STREET_PREFIX.sub("", street.strip()) or None
    house = raw_address.get("budynek")
    apartment = raw_address.get("lokal")
    postal_code = _normalize_postal_code(raw_address.get("kod"))
    city = raw_address.get("miasto")

    status = firm.get("status")
    return {
        "name": firm.get("nazwa"),
        "nip": owner.get("nip"),
        "regon": owner.get("regon"),
        "legal_form": "osoba fizyczna prowadząca działalność gospodarczą",
        "status": status.strip() if isinstance(status, str) and status.strip() else None,
        "started_on": _started_on(firm.get("dataRozpoczecia")),
        "address": {
            "street": street,
            "house_number": house,
            "apartment_number": apartment,
            "postal_code": postal_code,
            "city": city,
            "voivodeship": _normalize_voivodeship(raw_address.get("wojewodztwo")),
            "county": _name(raw_address.get("powiat")),
            "municipality": _name(raw_address.get("gmina")),
            "teryt": _terc(raw_address.get("terc")),
            "formatted": _format_address(street, house, apartment, postal_code, city),
        },
        "pkd": _map_ceidg_pkd(firm),
    }


def merge_company(whitelist: dict | None, krs: dict | None, ceidg: dict | None = None) -> dict:
    """Laczy dane: rejestr szczegolowy (KRS albo CEIDG) ma pierwszenstwo dla nazwy i adresu,
    biala lista dla statusu VAT. Biala lista moze byc pusta (firma bez VAT, tylko CEIDG)."""
    whitelist = whitelist or {}
    details = krs or ceidg or {}
    address = details.get("address")
    if not address or not address.get("formatted"):
        text = whitelist.get("address_formatted")
        address = {"formatted": text} if text else None

    return {
        "name": details.get("name") or whitelist.get("name"),
        "nip": whitelist.get("nip") or details.get("nip"),
        "regon": whitelist.get("regon") or details.get("regon"),
        "krs": whitelist.get("krs"),
        "legal_form": details.get("legal_form"),
        "vat_status": whitelist.get("vat_status"),
        "status": (ceidg or {}).get("status"),
        "started_on": (ceidg or {}).get("started_on") or (krs or {}).get("started_on"),
        "address": address,
        "pkd": details.get("pkd") or [],
    }