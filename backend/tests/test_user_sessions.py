"""Refresh tokens that change on use and can be revoked, and password hashes."""

from datetime import datetime, timedelta, timezone

import bcrypt
import pytest

from app.core.security import create_refresh_token, hash_password, verify_password
from app.core.security import auth as hashing
from app.models import User, UserSession
from tests.worker import work

AUTH = "/api/v1/auth"
ACCOUNT = {"email": "a@example.com", "password": "password-1"}


@pytest.fixture
def token(client):
    return client.post(f"{AUTH}/register", json=ACCOUNT).json()["refresh_token"]


def _refresh(client, token):
    return client.post(f"{AUTH}/refresh", json={"refresh_token": token})


def _let_time_pass(db):
    db.query(UserSession).update(
        {"rotated_at": datetime.now(timezone.utc) - timedelta(minutes=1)}
    )
    db.commit()


def test_logout_ends_the_session_and_only_that_one(client, token):
    other = client.post(f"{AUTH}/login", json=ACCOUNT).json()["refresh_token"]
    assert client.post(f"{AUTH}/logout", json={"refresh_token": token}).status_code == 204
    assert _refresh(client, token).status_code == 401
    assert _refresh(client, other).status_code == 200


def test_a_copied_token_ends_the_session_for_everybody(client, token, db):
    newer = _refresh(client, token).json()["refresh_token"]
    newest = _refresh(client, newer).json()["refresh_token"]
    _let_time_pass(db)
    assert _refresh(client, newer).status_code == 401
    assert _refresh(client, newest).status_code == 401


def test_repeating_the_last_token_at_once_is_not_theft(client, token):
    first, second = _refresh(client, token), _refresh(client, token)
    assert (first.status_code, second.status_code) == (200, 200)
    assert _refresh(client, second.json()["refresh_token"]).status_code == 200


def test_a_token_from_the_previous_release_still_works(client, token, db):
    user = db.query(User).one()
    old = create_refresh_token(subject=str(user.id), organization_id=user.organization_id)
    assert _refresh(client, _refresh(client, old).json()["refresh_token"]).status_code == 200


def test_a_disabled_user_gets_no_new_tokens(client, token, db):
    db.query(User).update({"is_active": False})
    db.commit()
    assert _refresh(client, token).status_code == 401


def test_expired_sessions_are_cleaned_up(client, token, db):
    past = datetime.now(timezone.utc) - timedelta(days=1)
    client.post(f"{AUTH}/login", json=ACCOUNT)
    db.query(UserSession).filter(UserSession.id == db.query(UserSession).first().id).update(
        {"expires_at": past}
    )
    db.commit()
    from app.core import jobs

    jobs.enqueue(db, "cleanup", {})
    db.commit()
    assert work() == ["cleanup done"]
    assert db.query(UserSession).count() == 1


def test_signing_in_replaces_a_bcrypt_hash(client, token, db):
    old = bcrypt.hashpw(ACCOUNT["password"].encode(), bcrypt.gensalt()).decode()
    db.query(User).update({"hashed_password": old})
    db.commit()
    wrong = client.post(f"{AUTH}/login", json={**ACCOUNT, "password": "wrong"})
    assert wrong.status_code == 401
    assert db.query(User.hashed_password).scalar() == old
    assert client.post(f"{AUTH}/login", json=ACCOUNT).status_code == 200
    db.expire_all()
    new = db.query(User.hashed_password).scalar()
    assert new.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert client.post(f"{AUTH}/login", json=ACCOUNT).status_code == 200
    db.expire_all()
    assert db.query(User.hashed_password).scalar() == new


def test_every_byte_of_a_long_password_counts():
    long = "x" * 100
    hashed = hash_password(long)
    assert verify_password(long, hashed)
    assert not verify_password("x" * 99, hashed)


@pytest.mark.parametrize("hashed", [None, "bcrypt", "argon2"])
def test_a_sign_in_costs_both_hashes_whoever_it_is(monkeypatch, hashed):
    made = {
        None: None,
        "bcrypt": bcrypt.hashpw(b"right", bcrypt.gensalt()).decode(),
        "argon2": hash_password("right"),
    }[hashed]
    used = []
    real = hashing.verify_password
    monkeypatch.setattr(
        hashing, "verify_password", lambda p, h: used.append(h[:2] == "$2") or real(p, h)
    )
    assert hashing.check_sign_in("right", made) is (hashed is not None)
    assert sorted(used) == [False, True]
    assert not hashing.check_sign_in("wrong", made)
