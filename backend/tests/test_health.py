"""Tests for the dependency health checks (/health/ready support)."""

from unittest.mock import patch

from app.core.health import check_dependencies, dependencies_healthy


class TestCheckDependencies:
    def test_qdrant_skipped_when_disabled(self, monkeypatch):
        monkeypatch.setattr(
            "app.core.config.get_settings",
            lambda: _settings(qdrant_enabled=False),
        )
        with patch("app.db.session.SessionLocal"):
            with patch("redis.from_url") as mock_from_url:
                mock_from_url.return_value.ping.return_value = True
                deps = check_dependencies()
                assert deps["qdrant"] == "skipped"
                assert deps["database"] == "ok"
                assert deps["redis"] == "ok"
                assert dependencies_healthy()

    def test_qdrant_checked_when_enabled(self, monkeypatch):
        monkeypatch.setattr(
            "app.core.config.get_settings",
            lambda: _settings(qdrant_enabled=True),
        )
        with patch("app.db.session.SessionLocal"):
            with patch("redis.from_url"):
                with patch("qdrant_client.QdrantClient") as mock_client:
                    mock_client.return_value.get_collections.return_value = None
                    deps = check_dependencies()
                    assert deps["qdrant"] == "ok"

    def test_redis_skipped_when_no_url(self, monkeypatch):
        monkeypatch.setattr(
            "app.core.config.get_settings",
            lambda: _settings(redis_url=""),
        )
        with patch("app.db.session.SessionLocal"):
            deps = check_dependencies()
            assert deps["redis"] == "skipped"

    def test_disabled_service_not_a_failure(self, monkeypatch):
        monkeypatch.setattr(
            "app.core.config.get_settings",
            lambda: _settings(qdrant_enabled=False),
        )
        with patch("app.db.session.SessionLocal"):
            with patch("redis.from_url") as mock_from_url:
                mock_from_url.return_value.ping.return_value = True
                assert dependencies_healthy()


def _fake_state(monkeypatch, **services):
    monkeypatch.setattr("app.core.health.check_dependencies", lambda: services)


def test_ready_is_503_without_the_database(client, monkeypatch):
    _fake_state(monkeypatch, database="error: OperationalError", redis="ok")
    r = client.get("/health/ready")
    assert (r.status_code, r.json()["status"]) == (503, "unavailable")


def test_ready_stays_up_when_an_optional_service_is_down(client, monkeypatch):
    _fake_state(monkeypatch, database="ok", redis="error: ConnectionError")
    r = client.get("/health/ready")
    assert (r.status_code, r.json()["status"]) == (200, "degraded")


def test_disabled_services_count_as_healthy(client, monkeypatch):
    """The installers wait for "healthy" with Qdrant switched off."""
    _fake_state(monkeypatch, database="ok", redis="ok", qdrant="skipped")
    assert client.get("/health/ready").json()["status"] == "healthy"


def test_errors_do_not_reveal_connection_details(monkeypatch):
    def boom():
        raise RuntimeError("could not connect to postgresql://user:hunter2@db")

    monkeypatch.setattr("app.db.session.SessionLocal", boom)
    assert "hunter2" not in str(check_dependencies())


def _settings(qdrant_enabled=True, redis_url="redis://localhost:6379/0"):
    from types import SimpleNamespace

    return SimpleNamespace(
        qdrant_enabled=qdrant_enabled,
        qdrant_url="http://localhost:6333",
        redis_url=redis_url,
    )


def _auth(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "h@example.com", "password": "testpass123", "organization_name": "H"},
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_developer_connectivity_test_reports_the_database(client):
    r = client.get("/api/v1/developer/connectivity-test", headers=_auth(client))
    assert r.status_code == 200, r.text
    assert next(s for s in r.json() if s["service"] == "database")["status"] == "healthy"
