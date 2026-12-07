import pytest

from app.companies.cache import TTLCache
from app.companies.exceptions import CompanyNotFound, RegistryUnavailable
from app.companies.service import CompanyLookupService

NIP = "7740001454"


class FakeWhitelist:
    def __init__(self, subject=None, error=None):
        self.subject = subject
        self.error = error
        self.calls = 0

    async def search(self, kind, value):
        self.calls += 1
        if self.error:
            raise self.error
        return self.subject


class FakeKrs:
    def __init__(self, extract=None, error=None):
        self.extract = extract
        self.error = error
        self.calls = 0

    async def get_current_extract(self, krs):
        self.calls += 1
        if self.error:
            raise self.error
        return self.extract


class FakeCeidg:
    def __init__(self, firm=None, error=None, enabled=True):
        self.firm = firm
        self.error = error
        self.enabled = enabled
        self.calls = []

    async def get_firm(self, kind, value):
        self.calls.append((kind, value))
        if self.error:
            raise self.error
        return self.firm


FIRM = {
    "nazwa": "JAN KOWALSKI",
    "wlasciciel": {"nip": NIP, "regon": "123456785", "imie": "Jan"},
    "adresDzialalnosci": {"miasto": "Lodz", "wojewodztwo": "LODZKIE"},
    "status": "AKTYWNY",
    "pkdGlowny": {"kod": "6201Z"},
}
SUBJECT_NO_KRS = {"name": "JAN KOWALSKI", "nip": NIP, "statusVat": "Czynny", "krs": None}
SUBJECT_WITH_KRS = {"name": "ACME SP. Z O.O.", "nip": NIP, "statusVat": "Czynny", "krs": "0000028860"}


def make_service(whitelist, krs=None, ceidg=None):
    return CompanyLookupService(
        whitelist=whitelist,
        krs=krs or FakeKrs(),
        cache=TTLCache(ttl_seconds=60),
        ceidg=ceidg,
    )


@pytest.mark.anyio
async def test_sole_proprietor_gets_data_from_whitelist_and_ceidg():
    ceidg = FakeCeidg(FIRM)
    service = make_service(FakeWhitelist(SUBJECT_NO_KRS), ceidg=ceidg)

    result = await service.lookup(NIP)

    assert result.sources == ["mf_whitelist", "ceidg"]
    assert result.vat_status == "Czynny"
    assert result.status == "AKTYWNY"
    assert result.address.voivodeship == "lodzkie"
    assert result.pkd[0].code == "62.01.Z"
    assert ceidg.calls == [("nip", NIP)]


@pytest.mark.anyio
async def test_company_with_krs_does_not_call_ceidg():
    ceidg = FakeCeidg(FIRM)
    service = make_service(
        FakeWhitelist(SUBJECT_WITH_KRS), krs=FakeKrs({"odpis": {}}), ceidg=ceidg
    )

    result = await service.lookup(NIP)

    assert "ceidg" not in result.sources
    assert ceidg.calls == []


@pytest.mark.anyio
async def test_not_on_whitelist_but_in_ceidg_is_found():
    service = make_service(FakeWhitelist(None), ceidg=FakeCeidg(FIRM))

    result = await service.lookup(NIP)

    assert result.sources == ["ceidg"]
    assert result.name == "JAN KOWALSKI"
    assert result.vat_status is None


@pytest.mark.anyio
async def test_not_anywhere_raises_not_found():
    service = make_service(FakeWhitelist(None), ceidg=FakeCeidg(None))

    with pytest.raises(CompanyNotFound):
        await service.lookup(NIP)


@pytest.mark.anyio
async def test_not_on_whitelist_and_ceidg_disabled_raises_not_found():
    ceidg = FakeCeidg(FIRM, enabled=False)
    service = make_service(FakeWhitelist(None), ceidg=ceidg)

    with pytest.raises(CompanyNotFound):
        await service.lookup(NIP)
    assert ceidg.calls == []


@pytest.mark.anyio
async def test_without_ceidg_client_behaves_as_before():
    service = make_service(FakeWhitelist(SUBJECT_NO_KRS), ceidg=None)

    result = await service.lookup(NIP)

    assert result.sources == ["mf_whitelist"]


@pytest.mark.anyio
async def test_ceidg_down_after_whitelist_hit_degrades_and_is_not_cached():
    whitelist = FakeWhitelist(SUBJECT_NO_KRS)
    ceidg = FakeCeidg(error=RegistryUnavailable("ceidg", "down"))
    service = make_service(whitelist, ceidg=ceidg)

    first = await service.lookup(NIP)
    await service.lookup(NIP)

    assert first.sources == ["mf_whitelist"]
    assert whitelist.calls == 2  # niepelny wynik nie trafil do cache


@pytest.mark.anyio
async def test_ceidg_down_when_whitelist_has_nothing_gives_unavailable_not_404():
    ceidg = FakeCeidg(error=RegistryUnavailable("ceidg", "down"))
    service = make_service(FakeWhitelist(None), ceidg=ceidg)

    with pytest.raises(RegistryUnavailable):
        await service.lookup(NIP)


@pytest.mark.anyio
async def test_complete_result_is_cached():
    whitelist = FakeWhitelist(SUBJECT_NO_KRS)
    ceidg = FakeCeidg(FIRM)
    service = make_service(whitelist, ceidg=ceidg)

    await service.lookup(NIP)
    await service.lookup(NIP)

    assert whitelist.calls == 1
    assert len(ceidg.calls) == 1