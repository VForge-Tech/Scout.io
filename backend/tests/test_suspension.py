import pytest

from app.models import Organization
from tests.test_admin import _admin_headers


@pytest.fixture
def tenant(client):
    r = client.post(
        "/api/v1/auth/register", json={"email": "t@example.com", "password": "testpass123"}
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    org = client.get("/api/v1/organizations/me", headers=headers).json()["id"]
    bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers).json()["id"]
    key = client.post("/api/v1/developer/api-keys", json={"name": "k"}, headers=headers)
    visitor = client.post("/api/v1/widget/sessions", json={"chatbot_id": bot}).json()
    return {
        "org": org,
        "bot": bot,
        "calls": [
            ("GET", "/api/v1/chatbots", None, headers),
            ("GET", "/api/v1/chatbots", None, {"X-API-Key": key.json()["full_key"]}),
            ("POST", "/api/v1/widget/sessions", {"chatbot_id": bot}, {}),
            (
                "GET",
                "/api/v1/organizations/me",
                None,
                headers,
            ),
        ],
        "widget": {"Authorization": f"Bearer {visitor['token']}"},
        "headers": headers,
    }


def _statuses(client, tenant):
    return {
        client.request(method, path, json=body, headers=headers).status_code
        for method, path, body, headers in tenant["calls"]
    }


def test_suspending_stops_a_tenant_and_can_be_lifted(client, db, tenant):
    admin = _admin_headers(client, db)
    path = f"/api/v1/admin/organizations/{tenant['org']}"
    # A tenant writing the old configuration key changes nothing.
    client.put(
        "/api/v1/organizations/me",
        json={"configuration": {"suspended": True}},
        headers=tenant["headers"],
    )
    assert _statuses(client, tenant) == {200}

    assert client.patch(path, json={"suspended": True}, headers=admin).status_code == 200
    assert _statuses(client, tenant) == {403}
    for route in ("messages", "messages/stream"):
        r = client.post(
            f"/api/v1/widget/{route}", json={"content": "hi"}, headers=tenant["widget"]
        )
        assert r.status_code == 403
    assert client.get(path, headers=admin).json()["suspended_at"]

    assert client.patch(path, json={"suspended": False}, headers=admin).status_code == 200
    assert _statuses(client, tenant) == {200}


def test_admin_changes_to_the_configuration_are_saved(client, db, tenant):
    admin = _admin_headers(client, db)
    path = f"/api/v1/admin/organizations/{tenant['org']}"
    for change in ({"a": 1}, {"b": 2}):
        assert client.patch(path, json=change, headers=admin).status_code == 200
    db.expire_all()
    row = db.query(Organization).filter(Organization.name != "Test Org").one()
    assert row.configuration == {"a": 1, "b": 2}
    assert client.patch(path, json={"suspended": "no"}, headers=admin).status_code == 422
