"""Testy klienta z atrapa transportu HTTP. Wymagaja prawdziwego httpx."""
import httpx
import pytest

from app.companies.clients.ceidg import CeidgClient
from app.companies.exceptions import RegistryUnavailable


def make_client(handler, token="secret-token"):
    return CeidgClient(token=token, transport=httpx.MockTransport(handler))


@pytest.mark.anyio
async def test_sends_token_and_query_and_returns_firm():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["query"] = dict(request.url.params)
        seen["path"] = request.url.path
        return httpx.Response(200, json={"firma": [{"id": "1", "status": "AKTYWNY"}]})

    firm = await make_client(handler).get_firm("nip", "7740001454")

    assert firm["id"] == "1"
    assert seen["auth"] == "Bearer secret-token"
    assert seen["query"] == {"nip": "7740001454"}
    assert seen["path"].endswith("/firma")


@pytest.mark.anyio
@pytest.mark.parametrize("status", [204, 404])
async def test_no_content_and_not_found_mean_no_firm(status):
    client = make_client(lambda request: httpx.Response(status))

    assert await client.get_firm("nip", "7740001454") is None


@pytest.mark.anyio
@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
async def test_error_statuses_become_registry_unavailable(status):
    client = make_client(lambda request: httpx.Response(status))

    with pytest.raises(RegistryUnavailable):
        await client.get_firm("nip", "7740001454")


@pytest.mark.anyio
async def test_html_with_status_200_becomes_registry_unavailable():
    client = make_client(lambda request: httpx.Response(200, text="<html>przerwa</html>"))

    with pytest.raises(RegistryUnavailable):
        await client.get_firm("nip", "7740001454")


@pytest.mark.anyio
async def test_network_error_becomes_registry_unavailable():
    def handler(request):
        raise httpx.ConnectError("no network")

    with pytest.raises(RegistryUnavailable):
        await make_client(handler).get_firm("nip", "7740001454")


@pytest.mark.anyio
async def test_own_request_budget_stops_before_hitting_the_api():
    client = make_client(lambda request: httpx.Response(204))

    for _ in range(45):
        await client.get_firm("nip", "7740001454")

    with pytest.raises(RegistryUnavailable):
        await client.get_firm("nip", "7740001454")