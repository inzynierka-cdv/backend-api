import pytest

from app.companies.clients.ceidg import CeidgClient, pick_firm
from app.companies.exceptions import RegistryUnavailable


def test_pick_firm_prefers_active_entry():
    payload = {"firma": [{"id": "1", "status": "WYKRESLONY"}, {"id": "2", "status": "AKTYWNY"}]}

    assert pick_firm(payload)["id"] == "2"


def test_pick_firm_falls_back_to_first_entry():
    payload = {"firma": [{"id": "1", "status": "WYKRESLONY"}, {"id": "2", "status": "ZAWIESZONY"}]}

    assert pick_firm(payload)["id"] == "1"


def test_pick_firm_accepts_firmy_key_list_and_single_object():
    assert pick_firm({"firmy": [{"id": "1"}]})["id"] == "1"
    assert pick_firm([{"id": "1"}])["id"] == "1"
    assert pick_firm({"id": "1", "nazwa": "X"})["id"] == "1"


def test_pick_firm_empty_list_means_not_found():
    assert pick_firm({"firma": []}) is None
    assert pick_firm([]) is None


@pytest.mark.parametrize("payload", [{"foo": 1}, "html", None, 5, {"firma": "x"}])
def test_pick_firm_unknown_shape_is_an_error_not_a_miss(payload):
    with pytest.raises(ValueError):
        pick_firm(payload)


def test_client_without_token_is_disabled():
    assert CeidgClient(token="").enabled is False
    assert CeidgClient(token="   ").enabled is False
    assert CeidgClient(token="abc").enabled is True


def test_bearer_prefix_and_spaces_in_token_are_removed():
    client = CeidgClient(token="  Bearer abc.def.ghi \n")

    assert client._token == "abc.def.ghi"


@pytest.mark.anyio
async def test_disabled_client_raises_unavailable():
    with pytest.raises(RegistryUnavailable):
        await CeidgClient(token="").get_firm("nip", "7740001454")


@pytest.mark.anyio
async def test_unsupported_kind_is_rejected():
    with pytest.raises(ValueError):
        await CeidgClient(token="abc").get_firm("pesel", "1")