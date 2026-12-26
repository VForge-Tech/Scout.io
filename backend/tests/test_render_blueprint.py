"""The settings in render.yaml start the demo as intended."""

import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

from app.core.config import Settings

BLUEPRINT = Path(__file__).resolve().parents[2] / "render.yaml"


def test_the_blueprint_is_a_closed_and_capped_demo(monkeypatch):
    (service,) = yaml.safe_load(BLUEPRINT.read_text(encoding="utf-8"))["services"]
    variables = {v["key"]: v for v in service["envVars"]}
    for name in ("DATABASE_URL", "MIGRATION_DATABASE_URL", "REDIS_URL", "GEMINI_API_KEY"):
        assert variables[name] == {"key": name, "sync": False}  # never a value in the file
    for name, variable in variables.items():
        if "value" in variable:
            monkeypatch.setenv(name, variable["value"])
    settings = Settings()
    assert settings.demo_enabled and not settings.registration_enabled
    assert not settings.expose_metrics and not settings.mock_llm
    assert 0 < settings.ai_daily_budget_usd <= 1
    assert settings.uses_redis_memory and not settings.celery_enabled
    assert settings.fallback_models == []
    assert settings.cors_origins == json.loads(variables["CORS_ORIGINS"]["value"])
    unknown = {n for n in variables if n.lower() not in Settings.model_fields}
    assert unknown == {"PORT", "DEPLOYMENT_ENV"}  # anything else would be a typo


def _start(env):
    """The settings in a process that has nothing else set, as on the host."""
    system = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP")}
    return subprocess.run(
        [sys.executable, "-c", "from app.core.config import get_settings; get_settings()"],
        cwd=BLUEPRINT.parent / "backend",
        env={**system, "SCOUT_DOTENV": "off", **env},
        capture_output=True,
        text=True,
    )


def test_nothing_is_missing_from_the_blueprint():
    (service,) = yaml.safe_load(BLUEPRINT.read_text(encoding="utf-8"))["services"]
    env = {v["key"]: v.get("value", "entered-by-the-owner") for v in service["envVars"]}
    started = _start(env)
    assert started.returncode == 0, started.stderr
    with_qdrant = _start({**env, "QDRANT_ENABLED": "true"})
    assert "Set QDRANT_URL" in with_qdrant.stderr
