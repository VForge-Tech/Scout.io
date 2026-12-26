"""Both SDKs against the running API, so their paths and fields cannot drift apart."""

import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from app.core.config import get_settings
from app.core.knowledge.engine import KnowledgeEngine
from app.main import app

SDK = Path(__file__).resolve().parents[2] / "sdk"
sys.path.append(str(SDK / "python"))

from scout_sdk import ScoutClient, ScoutConfig  # noqa: E402

NODE_CALLS = """
const { ScoutClient } = require(process.argv[1]);
const [baseUrl, apiKey, bot] = process.argv.slice(2);
(async () => {
  const client = new ScoutClient({ baseUrl, apiKey });
  const first = await client.sendMessage(bot, "When are you open?");
  const second = await client.sendMessage(bot, "On weekends?", first.session_id);
  const history = await client.getHistory(first.session_id);
  const found = await client.searchKnowledge("open", { topK: 1, chatbotId: bot });
  console.log(JSON.stringify({ first, second, history, found }));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.fixture
def account(client, monkeypatch):
    offline = get_settings().model_copy(update={"mock_llm": True, "mock_llm_latency_ms": 0})
    for module in ("app.core.knowledge.embeddings", "app.core.ai.router"):
        monkeypatch.setattr(f"{module}.settings", offline)
    r = client.post(
        "/api/v1/auth/register", json={"email": "dev@example.com", "password": "testpass123"}
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    org = client.get("/api/v1/organizations/me", headers=headers).json()["id"]
    bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=headers).json()["id"]
    key = client.post("/api/v1/developer/api-keys", json={"name": "sdk"}, headers=headers)
    KnowledgeEngine().replace_source("s1", org, ["We are open on weekdays."], {"chatbot_id": bot})
    return key.json()["full_key"], bot


def _check(first, second, history, found):
    assert first["reply"] and second["session_id"] == first["session_id"]
    # SQLite stores whole seconds, so the order is checked on PostgreSQL only.
    assert sorted(m["role"] for m in history) == ["assistant"] * 2 + ["user"] * 2
    assert "On weekends?" in [m["content"] for m in history]
    assert [p["text"] for p in found] == ["We are open on weekdays."]


def test_python(client, account):
    key, bot = account
    sdk = ScoutClient(ScoutConfig(key, "http://testserver/"), http=client)
    first = sdk.send_message(bot, "When are you open?")
    second = sdk.send_message(bot, "On weekends?", first["session_id"])
    history = sdk.get_history(first["session_id"])
    _check(first, second, history, sdk.search_knowledge("open", top_k=1, chatbot_id=bot))
    with pytest.raises(ValueError):
        sdk.send_message(bot, "Hi", "another-session")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_javascript(account):
    key, bot = account
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, args=([listener],), daemon=True)
        thread.start()
        while not server.started:
            assert thread.is_alive()
            time.sleep(0.02)
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        try:
            done = subprocess.run(
                ["node", "-e", NODE_CALLS, str(SDK / "js/src/index.js"), base, key, bot],
                capture_output=True,
                text=True,
                timeout=60,
            )
        finally:
            server.should_exit = True
            thread.join(timeout=10)
    assert done.returncode == 0, done.stderr
    _check(**json.loads(done.stdout))
