import pytest

from app.core.secrets import SecretManager


class Vault:
    url = "http://vault"

    def is_available(self):
        return True

    def read_secret(self, path, key=None):
        return {"scout-io/production/jwt_secret": "from-vault"}.get(path)


def test_production_starts_without_the_optional_secrets(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "from-the-environment")
    monkeypatch.setenv("DATABASE_URL", "from-the-environment")
    secrets = SecretManager(vault_client=Vault(), env="production")
    assert secrets.get_jwt_secret() == "from-vault"
    # Not set in Vault, and the environment does not count in production.
    assert secrets.get_openai_api_key() is None
    with pytest.raises(RuntimeError):
        secrets.get_database_url()
