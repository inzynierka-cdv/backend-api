import httpx
import pytest

from app.companies.clients.ceidg import CeidgClient
from app.companies.clients.krs import KrsClient
from app.companies.exceptions import RegistryUnavailable
from app.companies.registry_cache import MemoryRegistryCache


def _ceidg(handler, cache):
    return CeidgClient(token="secret", transport=httpx.MockTransport(handler), cache=cache)


@pytest.mark.anyio
async def test_ceidg_nip_and_regon_share_one_http_call():
    calls = {"count": 0}

    def handler(request):
        calls["count"] += 1
        return httpx.Response(
            200,
            json={
                "firma": [
                    {
                        "nazwa": "JAN",
                        "status": "AKTYWNY",
                        "wlasciciel": {"nip": "7740001454", "regon": "123456785"},
                    }
                ]
            },
        )

    client = _ceidg(handler, MemoryRegistryCache())

    first = await client.get_firm("nip", "7740001454")
    second = await client.get_firm("nip", "7740001454")
    by_regon = await client.get_firm("regon", "123456785")

    assert calls["count"] == 1
    assert first["nazwa"] == "JAN"
    assert second == first
    assert by_regon == first


@pytest.mark.anyio
async def test_ceidg_network_error_is_not_cached():
    calls = {"count": 0}

    def handler(request):
        calls["count"] += 1
        if calls["count"] == 1:
            raise httpx.ConnectError("no network")
        return httpx.Response(204)

    client = _ceidg(handler, MemoryRegistryCache())

    with pytest.raises(RegistryUnavailable):
        await client.get_firm("nip", "7740001454")
    assert await client.get_firm("nip", "7740001454") is None
    assert calls["count"] == 2


@pytest.mark.anyio
async def test_krs_second_lookup_does_not_call_http():
    calls = {"count": 0}

    def handler(request):
        calls["count"] += 1
        return httpx.Response(200, json={"odpis": {"dane": {}}})

    client = KrsClient(cache=MemoryRegistryCache(), transport=httpx.MockTransport(handler))

    first = await client.get_current_extract("28860")
    second = await client.get_current_extract("0000028860")

    assert calls["count"] == 1
    assert first == second
