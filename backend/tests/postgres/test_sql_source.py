"""The SQL connector against a real server, with a role that may write."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.core.knowledge.connectors.base import ConnectorConfig
from app.core.knowledge.connectors.sql_connector import SQLConnector
from app.core.net import OutboundError
from app.db.session import platform_session


def _sync(database, query, **config):
    uri = database.app_url.render_as_string(hide_password=False)
    source = ConnectorConfig(
        uuid.uuid4(), uuid.uuid4(), None, "sql", uri=uri, config={"query": query, **config}
    )
    return [body for body, _ in SQLConnector().sync(source)]


@pytest.fixture
def allowed(database, monkeypatch):
    monkeypatch.setattr(get_settings(), "outbound_allow_private_hosts", [database.app_url.host])


def test_the_platforms_own_database_is_refused(database):
    with pytest.raises(OutboundError, match="public internet"):
        _sync(database, "SELECT 1")


def test_rows_are_read_up_to_the_limit(database, allowed):
    assert _sync(database, "SELECT n, '50% :x' FROM generate_series(1, 9) n;", limit=2) == [
        "1 | 50% :x",
        "2 | 50% :x",
    ]


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("SELECT lo_create(0)", "read-only transaction"),
        (
            "WITH x AS (INSERT INTO system_config (key) VALUES ('x') RETURNING 1) SELECT * FROM x",
            "data-modifying",
        ),
    ],
)
def test_a_write_hidden_in_a_select_is_refused(database, allowed, query, reason):
    with pytest.raises(DBAPIError, match=reason):
        _sync(database, query)
    with platform_session() as db:
        assert db.execute(text("SELECT count(*) FROM system_config")).scalar() == 0
