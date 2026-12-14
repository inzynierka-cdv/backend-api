import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.calls.dependencies import get_call_repository
from app.calls.repository import CallSourceUnavailable, InMemoryCallRepository
from app.main import app
from app.shortlist.models import ShortlistItem
from app.shortlist.router import get_shortlist_repo
from app.shortlist.store import MemoryShortlistRepository, ShortlistUpdate, SqlShortlistRepository, merge_into

CREDENTIALS = {"email": "short@example.com", "password": "supersecret"}


@pytest.fixture(autouse=True)
def no_merged_calls():
    """No call was merged unless a test says so, and the shortlist never asks a real loader-api."""
    app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository()
    yield
    app.dependency_overrides.pop(get_call_repository, None)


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


def test_a_saved_call_that_was_merged_comes_back_under_its_new_id(client):
    repo = MemoryShortlistRepository()
    app.dependency_overrides[get_shortlist_repo] = lambda: repo
    login(client)
    client.put("/shortlist/263", json={"starred": True})

    app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository(merged={"263": "94"})
    [item] = client.get("/shortlist").json()

    assert (item["callId"], item["starred"], item["status"]) == ("94", True, "SAVED")
    assert [call_id for _, call_id in repo._rows] == ["94"]


def test_one_call_saved_under_both_ids_keeps_one_row(client):
    repo = MemoryShortlistRepository()
    app.dependency_overrides[get_shortlist_repo] = lambda: repo
    login(client)
    client.put("/shortlist/263", json={"starred": True})
    client.put("/shortlist/94", json={"status": "LATER"})

    app.dependency_overrides[get_call_repository] = lambda: InMemoryCallRepository(merged={"263": "94"})
    [item] = client.get("/shortlist").json()

    # The star stays and the later change decides the status
    assert (item["callId"], item["starred"], item["status"]) == ("94", True, "LATER")


def test_the_shortlist_reads_as_stored_when_calls_are_unavailable(client):
    class Down(InMemoryCallRepository):
        def aliases(self, call_ids):
            raise CallSourceUnavailable("loader-api is down")

    repo = MemoryShortlistRepository()
    app.dependency_overrides[get_shortlist_repo] = lambda: repo
    login(client)
    client.put("/shortlist/263", json={"starred": True})

    app.dependency_overrides[get_call_repository] = lambda: Down()
    response = client.get("/shortlist")

    assert response.status_code == 200
    assert [item["callId"] for item in response.json()] == ["263"]


def test_the_shortlist_reads_as_stored_when_calls_are_not_configured(client):
    def not_configured():
        raise CallSourceUnavailable("LOADER_API_URL is not set")

    repo = MemoryShortlistRepository()
    app.dependency_overrides[get_shortlist_repo] = lambda: repo
    app.dependency_overrides[get_call_repository] = not_configured
    login(client)
    client.put("/shortlist/263", json={"starred": True})

    assert [item["callId"] for item in client.get("/shortlist").json()] == ["263"]


def test_sql_rename_moves_a_row_and_merges_a_duplicate():
    engine = create_engine("sqlite://")
    ShortlistItem.__table__.create(engine)
    repo = SqlShortlistRepository(sessionmaker(bind=engine, expire_on_commit=False))
    user_id = uuid.uuid4()
    repo.upsert(user_id, "263", ShortlistUpdate(starred=True))
    repo.upsert(user_id, "94", ShortlistUpdate(status="LATER"))
    repo.upsert(user_id, "17", ShortlistUpdate())

    # 5 was never saved
    repo.rename(user_id, {"263": "94", "17": "18", "5": "6"})

    items = {item.callId: item for item in repo.list(user_id)}
    assert set(items) == {"94", "18"}
    assert (items["94"].starred, items["94"].status) == (True, "LATER")
    assert items["18"].status == "SAVED"


def test_a_merge_keeps_the_status_of_the_later_change_and_any_star():
    now = datetime.now(timezone.utc)
    kept = ShortlistItem(call_id="94", status="SAVED", starred=False, updated_at=now)
    merged = ShortlistItem(call_id="263", status="LATER", starred=True, updated_at=now + timedelta(seconds=1))

    merge_into(kept, merged)

    assert (kept.status, kept.starred, kept.updated_at) == ("LATER", True, merged.updated_at)
