from app.main import app
from app.shortlist.router import get_shortlist_repo
from app.shortlist.store import MemoryShortlistRepository

CREDENTIALS = {"email": "short@example.com", "password": "supersecret"}


def login(client):
    assert client.post("/users/register", json=CREDENTIALS).status_code == 201
    assert client.post("/users/login", json=CREDENTIALS).status_code == 200


def test_shortlist_requires_a_session(client):
    assert client.get("/shortlist").status_code == 401
    assert client.put("/shortlist/296", json={"starred": True}).status_code == 401


def test_star_then_remove_keeps_one_row(client):
    repo = MemoryShortlistRepository()
    app.dependency_overrides[get_shortlist_repo] = lambda: repo
    login(client)

    assert client.get("/shortlist").json() == []

    starred = client.put("/shortlist/296", json={"starred": True, "status": "SAVED"})
    assert starred.status_code == 200
    assert starred.json()["callId"] == "296"
    assert starred.json()["starred"] is True
    assert starred.json()["status"] == "SAVED"

    later = client.put("/shortlist/296", json={"status": "LATER"})
    assert later.status_code == 200
    assert later.json()["status"] == "LATER"
    assert later.json()["starred"] is True

    assert client.delete("/shortlist/296").status_code == 204
    assert client.get("/shortlist").json() == []
    assert repo._rows == {}
