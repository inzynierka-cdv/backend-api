from app.companies.mappers import map_ceidg_firm, map_whitelist_subject, merge_company


def _firm(**overrides):
    firm = {
        "id": "abc-123",
        "nazwa": "JAN KOWALSKI USŁUGI INFORMATYCZNE",
        "wlasciciel": {
            "imie": "Jan",
            "nazwisko": "Kowalski",
            "nip": "7740001454",
            "regon": "123456785",
        },
        "adresDzialalnosci": {
            "ulica": "ul. Polna",
            "budynek": "12",
            "lokal": "3",
            "miasto": "Warszawa",
            "wojewodztwo": "MAZOWIECKIE",
            "kod": "00-001",
        },
        "status": "AKTYWNY",
        "pkdGlowny": {"kod": "6201Z"},
        "pkd": [{"kod": "6201Z"}, {"kod": "6202Z"}, "6311Z"],
        "email": "jan@example.pl",
        "telefon": "+48123456789",
    }
    firm.update(overrides)
    return firm


def test_basic_fields_are_mapped():
    data = map_ceidg_firm(_firm())

    assert data["name"] == "JAN KOWALSKI USŁUGI INFORMATYCZNE"
    assert data["nip"] == "7740001454"
    assert data["regon"] == "123456785"
    assert data["status"] == "AKTYWNY"
    assert data["legal_form"]


def test_address_is_mapped_and_voivodeship_lowercased():
    address = map_ceidg_firm(_firm())["address"]

    assert address["street"] == "Polna"  # bez prefiksu "ul."
    assert address["house_number"] == "12"
    assert address["apartment_number"] == "3"
    assert address["postal_code"] == "00-001"
    assert address["city"] == "Warszawa"
    assert address["voivodeship"] == "mazowieckie"
    assert address["formatted"] == "Polna 12/3, 00-001 Warszawa"


def test_pkd_codes_are_normalized_and_primary_comes_first():
    pkd = map_ceidg_firm(_firm())["pkd"]

    assert [item["code"] for item in pkd] == ["62.01.Z", "62.02.Z", "63.11.Z"]
    assert pkd[0]["primary"] is True
    assert all(item["primary"] is False for item in pkd[1:])


def test_primary_pkd_is_not_duplicated():
    pkd = map_ceidg_firm(_firm())["pkd"]

    assert len([item for item in pkd if item["code"] == "62.01.Z"]) == 1


def test_pkd_description_comes_from_nazwa_and_start_date_is_kept():
    data = map_ceidg_firm(
        _firm(
            dataRozpoczecia="2014-07-29",
            pkdGlowny={"kod": "6201Z", "nazwa": "Działalność związana z oprogramowaniem"},
            adresDzialalnosci={
                "ulica": "ul. Polna",
                "budynek": "12",
                "miasto": "Warszawa",
                "wojewodztwo": "MAZOWIECKIE",
                "kod": "00001",
            },
        )
    )

    assert data["pkd"][0]["description"] == "Działalność związana z oprogramowaniem"
    assert data["started_on"] == "2014-07-29"
    assert data["address"]["postal_code"] == "00-001"


def test_dotted_pkd_code_is_left_as_is():
    pkd = map_ceidg_firm(_firm(pkdGlowny={"kod": "62.01.Z"}, pkd=[]))["pkd"]

    assert pkd[0]["code"] == "62.01.Z"


def test_personal_data_is_not_passed_on():
    data = map_ceidg_firm(_firm())

    text = str(data)
    for secret in ("Jan", "Kowalski", "jan@example.pl", "+48123456789"):
        assert secret not in text.replace("JAN KOWALSKI USŁUGI INFORMATYCZNE", "")


def test_empty_firm_does_not_crash():
    data = map_ceidg_firm({})

    assert data["name"] is None
    assert data["pkd"] == []
    assert data["address"]["formatted"] is None


def test_garbage_fields_do_not_crash():
    data = map_ceidg_firm(
        {"wlasciciel": "x", "adresDzialalnosci": [], "pkd": "x", "pkdGlowny": 5, "status": 3}
    )

    assert data["address"]["street"] is None
    assert data["status"] is None


def test_merge_ceidg_only_company_without_whitelist():
    merged = merge_company(None, None, map_ceidg_firm(_firm()))

    assert merged["name"] == "JAN KOWALSKI USŁUGI INFORMATYCZNE"
    assert merged["nip"] == "7740001454"
    assert merged["krs"] is None
    assert merged["vat_status"] is None
    assert merged["status"] == "AKTYWNY"
    assert merged["address"]["voivodeship"] == "mazowieckie"


def test_merge_keeps_vat_status_from_whitelist_and_details_from_ceidg():
    whitelist = map_whitelist_subject(
        {"name": "JAN KOWALSKI", "nip": "7740001454", "statusVat": "Czynny"}
    )
    merged = merge_company(whitelist, None, map_ceidg_firm(_firm()))

    assert merged["vat_status"] == "Czynny"
    assert merged["address"]["city"] == "Warszawa"
    assert merged["pkd"][0]["code"] == "62.01.Z"


def test_merge_without_ceidg_keeps_old_behaviour():
    whitelist = map_whitelist_subject(
        {"name": "ACME", "nip": "7740001454", "workingAddress": "Polna 1, 00-001 Warszawa"}
    )
    merged = merge_company(whitelist, None)

    assert merged["status"] is None
    assert merged["address"] == {"formatted": "Polna 1, 00-001 Warszawa"}