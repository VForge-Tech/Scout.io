from datetime import datetime, timedelta, timezone

import bcrypt
import pytest

from app.core.security.api_key_auth import generate_api_key, hash_api_key
from app.models import ApiKey, Organization, User


@pytest.fixture
def signed_in(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "dev@example.com", "password": "testpass123", "organization_name": "Dev"},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def key(client, signed_in):
    r = client.post("/api/v1/developer/api-keys", json={"name": "ci"}, headers=signed_in)
    assert r.status_code == 201, r.text
    return r.json()["full_key"]


def _status(client, key, path="/api/v1/chatbots"):
    return client.get(path, headers={"X-API-Key": key}).status_code


def test_a_key_reads_and_writes_tenant_data(client, key):
    r = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers={"X-API-Key": key})
    assert r.status_code == 201, r.text
    # The SDKs send the key as a bearer token.
    listed = client.get("/api/v1/chatbots", headers={"Authorization": f"Bearer {key}"})
    assert [b["name"] for b in listed.json()] == ["Bot"]


def test_only_a_hash_is_stored(db, key):
    row = db.query(ApiKey).one()
    assert row.key_sha256 == hash_api_key(key)
    assert row.key_hash is None and key not in str(vars(row))


@pytest.mark.parametrize("bad", ["", "sco_", "sco_" + "0" * 64, "x" * 68, "sco_" + "0" * 5000])
def test_unknown_keys_are_refused(client, key, bad):
    assert _status(client, bad) == 401


def test_expired_and_revoked_keys_are_refused(client, db, key, signed_in):
    assert _status(client, key) == 200
    row = db.query(ApiKey).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    assert _status(client, key) == 401
    row.expires_at = datetime.now(timezone.utc) + timedelta(days=1)
    db.commit()
    assert _status(client, key) == 200
    client.delete(f"/api/v1/developer/api-keys/{row.id}", headers=signed_in)
    assert _status(client, key) == 401


def test_a_key_stops_working_with_its_user(client, db, key):
    user = db.query(User).one()
    user.is_active = False
    db.commit()
    assert _status(client, key) == 401


def test_a_key_does_not_follow_its_user_to_another_organization(client, db, key):
    other = Organization(name="Other")
    db.add(other)
    db.flush()
    db.query(User).one().organization_id = other.id
    db.commit()
    assert _status(client, key) == 401


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/developer/api-keys"),
        ("POST", "/api/v1/developer/api-keys"),
        ("GET", "/api/v1/auth/mfa/status"),
        ("POST", "/api/v1/auth/mfa/setup"),
        ("GET", "/api/v1/organizations/me/billing"),
        ("GET", "/api/v1/admin/organizations"),
    ],
)
def test_keys_cannot_reach_account_routes(client, db, key, method, path):
    user = db.query(User).one()
    user.role, user.mfa_enabled = "platform_admin", True
    db.commit()
    body = {"name": "x", "password": "testpass123"} if method == "POST" else None
    r = client.request(method, path, json=body, headers={"X-API-Key": key})
    assert (r.status_code, r.json()["detail"]) == (403, "API keys cannot be used here; sign in instead")


def test_an_old_bcrypt_key_works_and_is_upgraded(client, db, key, monkeypatch):
    old = generate_api_key()
    row = db.query(ApiKey).one()
    row.key_prefix, row.key_sha256 = old[:8], None
    row.key_hash = bcrypt.hashpw(old.encode(), bcrypt.gensalt()).decode()
    db.commit()
    assert _status(client, old) == 200
    db.expire_all()
    assert db.query(ApiKey).one().key_sha256 == hash_api_key(old)
    monkeypatch.setattr("bcrypt.checkpw", lambda *_: pytest.fail("bcrypt was used again"))
    assert _status(client, old) == 200


def test_last_used_is_written_at_most_once_a_minute(client, db, key):
    _status(client, key)
    first = db.query(ApiKey).one().last_used_at
    _status(client, key)
    db.expire_all()
    assert first is not None and db.query(ApiKey).one().last_used_at == first


@pytest.mark.parametrize("days", [0, -1, 366, 10**9])
def test_lifetime_is_bounded(client, signed_in, days):
    body = {"name": "x", "expires_in_days": days}
    r = client.post("/api/v1/developer/api-keys", json=body, headers=signed_in)
    assert r.status_code == 422
