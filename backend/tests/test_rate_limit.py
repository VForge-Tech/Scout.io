import time
from types import SimpleNamespace

import pyotp
import pytest
import redis

from app.core import rate_limit
from app.core.config import get_settings
from app.core.rate_limit import client_address, hit, parse_limit
from app.core.security import create_access_token, encrypt_totp_secret
from app.models import User

EMAIL = "o@example.com"


@pytest.fixture(autouse=True)
def fresh_counters():
    rate_limit._local.clear()
    rate_limit._redis_down_until = 0.0
    yield
    rate_limit._local.clear()
    rate_limit._redis_down_until = 0.0


@pytest.fixture
def limits(monkeypatch):
    def change(**values):
        for name, value in values.items():
            monkeypatch.setattr(get_settings(), name, value)

    return change


@pytest.fixture
def account(client):
    client.post("/api/v1/auth/register", json={"email": EMAIL, "password": "testpass123"})


def _login(client, password="wrong", email=EMAIL, address=None):
    headers = {"X-Forwarded-For": address} if address else {}
    body = {"email": email, "password": password}
    return client.post("/api/v1/auth/login", json=body, headers=headers)


def test_parse_limit():
    assert parse_limit("10/minute") == (10, 60)
    assert parse_limit("5/15 minutes") == (5, 900)


def test_wrong_passwords_are_limited_and_the_right_one_is_refused_too(client, account, limits):
    limits(login_failures_per_address="3/hour")
    assert [_login(client).status_code for _ in range(4)] == [401, 401, 401, 429]
    blocked = _login(client, "testpass123")
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0


def test_a_correct_password_clears_the_count(client, account, limits):
    limits(login_failures_per_address="3/hour")
    for _ in range(3):
        assert [_login(client).status_code, _login(client).status_code] == [401, 401]
        assert _login(client, "testpass123").status_code == 200


def test_a_stranger_does_not_lock_the_owner_out(client, account, limits):
    limits(login_failures_per_address="2/hour", trusted_proxy_count=1)
    assert [_login(client, address="203.0.113.1").status_code for _ in range(3)][-1] == 429
    assert _login(client, "testpass123", address="203.0.113.2").status_code == 200


def test_guesses_from_many_addresses_are_limited_per_account(client, account, limits):
    limits(login_failures_per_account="3/hour", trusted_proxy_count=1)
    codes = [_login(client, address=f"203.0.113.{i}").status_code for i in range(5)]
    assert codes == [401, 401, 401, 429, 429]


def test_logins_are_limited_per_address_across_accounts(client, limits):
    limits(rate_limit_login="2/minute")
    codes = [_login(client, email=f"u{i}@example.com").status_code for i in range(3)]
    assert codes == [401, 401, 429]


def test_second_factor_guesses_are_limited(client, db, account):
    secret = pyotp.random_base32()
    user = db.query(User).one()
    user.mfa_enabled, user.totp_secret = True, encrypt_totp_secret(secret)
    db.commit()
    token = create_access_token(str(user.id), extra_claims={"type": "mfa_verify"})

    def verify(code):
        body = {"mfa_token": token, "code": code}
        return client.post("/api/v1/auth/mfa/verify-login", json=body).status_code

    wrong = f"{(int(pyotp.TOTP(secret).now()) + 500_000) % 1_000_000:06d}"
    assert [verify(wrong) for _ in range(5)] == [401] * 5
    assert verify(pyotp.TOTP(secret).now()) == 429


def test_widget_sessions_and_messages_are_limited(client, account, limits):
    token = _login(client, "testpass123").json()["access_token"]
    bot = client.post(
        "/api/v1/chatbots", json={"name": "B"}, headers={"Authorization": f"Bearer {token}"}
    ).json()["id"]
    limits(rate_limit_per_ip="2/minute", rate_limit_per_session="0/minute")
    made = [client.post("/api/v1/widget/sessions", json={"chatbot_id": bot}) for _ in range(3)]
    assert [r.status_code for r in made] == [200, 200, 429]
    headers = {"Authorization": f"Bearer {made[0].json()['token']}"}
    for path in ("messages", "messages/stream"):
        r = client.post(f"/api/v1/widget/{path}", json={"content": "hi"}, headers=headers)
        assert r.status_code == 429


def test_counts_are_kept_in_redis_and_expire(fake_redis):
    hit("scope", "me", "5/minute")
    hit("scope", "me", "5/minute")
    assert int(fake_redis.get("limit:scope:me")) == 2
    assert 0 < fake_redis.ttl("limit:scope:me") <= 60
    assert rate_limit._local == {}


def test_limits_hold_without_redis(monkeypatch):
    calls = []

    def down():
        calls.append(1)
        raise redis.ConnectionError("down")

    monkeypatch.setattr(rate_limit, "get_redis_client", down)
    hit("s", "me", "1/minute")
    with pytest.raises(rate_limit.HTTPException) as refused:
        hit("s", "me", "1/minute")
    assert refused.value.status_code == 429
    assert len(calls) == 1  # not asked again on every request
    ended = rate_limit._local["limit:s:me"][0], time.monotonic() - 1
    rate_limit._local["limit:s:me"] = ended
    hit("s", "me", "1/minute")


@pytest.mark.parametrize(
    ("trusted", "header", "expected"),
    [
        (0, "1.1.1.1", "10.0.0.1"),
        (1, "1.1.1.1", "1.1.1.1"),
        (1, "6.6.6.6, 1.1.1.1", "1.1.1.1"),
        (2, "6.6.6.6, 1.1.1.1, 10.0.0.2", "1.1.1.1"),
        (2, "1.1.1.1", "10.0.0.1"),
        (1, "", "10.0.0.1"),
    ],
)
def test_client_address(limits, trusted, header, expected):
    limits(trusted_proxy_count=trusted)
    request = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.1"), headers={"X-Forwarded-For": header}
    )
    assert client_address(request) == expected
