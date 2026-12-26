"""Where settings and secrets come from."""

from unittest.mock import MagicMock

import pytest

from app.core import secrets


@pytest.fixture
def backend_root(tmp_path, monkeypatch):
    root = tmp_path / "repo" / "backend"
    root.mkdir(parents=True)
    monkeypatch.setattr(secrets, "BACKEND_ROOT", root)
    monkeypatch.setenv("SCOUT_DOTENV", "on")
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    # setenv first so monkeypatch removes whatever load_dotenv adds.
    monkeypatch.setenv("SCOUT_PROBE", "x")
    monkeypatch.delenv("SCOUT_PROBE")
    return root


def test_real_environment_wins_over_env_file(backend_root, monkeypatch):
    (backend_root / ".env").write_text("SCOUT_PROBE=from-file\n")
    monkeypatch.setenv("SCOUT_PROBE", "from-shell")
    secrets.load_env_file()
    assert secrets.os.environ["SCOUT_PROBE"] == "from-shell"


def test_env_file_in_a_parent_folder_is_ignored(backend_root):
    (backend_root.parent / ".env").write_text("SCOUT_PROBE=from-parent\n")
    secrets.load_env_file()
    assert "SCOUT_PROBE" not in secrets.os.environ


def test_env_file_is_used_in_development_only(backend_root, monkeypatch):
    (backend_root / ".env").write_text("SCOUT_PROBE=from-file\n")
    monkeypatch.setenv("DEPLOYMENT_ENV", "production")
    assert secrets.load_env_file() is False
    monkeypatch.setenv("DEPLOYMENT_ENV", "development")
    assert secrets.load_env_file() is True
    assert secrets.os.environ["SCOUT_PROBE"] == "from-file"


def test_vault_secret_is_the_value_not_the_whole_record():
    client = MagicMock()
    client.is_authenticated.return_value = True
    client.secrets.kv.v2.read_secret_version.return_value = {
        "data": {"data": {"value": "postgresql://db/app"}}
    }
    vault = secrets.VaultClient(url="http://vault", token="t")
    vault._client = client
    manager = secrets.SecretManager(vault_client=vault, env="production")
    assert manager.get_database_url() == "postgresql://db/app"
