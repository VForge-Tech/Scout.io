"""Provider outage drill: a real API process, a stand-in provider, many visitors.

    python scripts/outage_drill.py --redis redis://localhost:6379/9 \
        --database postgresql+psycopg2://postgres@localhost:5432/drill

Visitors keep asking while the provider misbehaves; meanwhile one caller checks
how long an ordinary request takes. Prints one JSON line per scenario. Give it
an empty throw-away database; no real provider is called. Vector search is off.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.fake_provider import FakeProvider  # noqa: E402

SCENARIOS = {
    "first model hangs": ["hangs", "error", "ok"],
    "all models hang": ["hangs", "hangs", "hangs"],
}


def drill(name: str, modes: list[str], options) -> dict:
    with FakeProvider() as provider:
        run = uuid.uuid4().hex[:6]  # so that breakers start closed
        models = [f"openai/{run}-{i}-{mode}" for i, mode in enumerate(modes)]
        base = f"http://127.0.0.1:{options.port}"
        env = os.environ | {
            "SCOUT_DOTENV": "off",
            "DATABASE_URL": options.database,
            "REDIS_URL": options.redis,
            "QDRANT_URL": "",
            "QDRANT_ENABLED": "false",
            "CELERY_ENABLED": "false",
            "CELERY_BROKER_URL": "memory://",
            "CELERY_RESULT_BACKEND": "cache+memory://",
            "JWT_SECRET": "outage-drill-only-not-a-secret-000",
            "OPENAI_API_KEY": "not-a-key",
            "OPENAI_API_BASE": provider.url,
            "OPENAI_BASE_URL": provider.url,
            "BALANCED_LLM_MODEL": models[0],
            "FALLBACK_MODELS": json.dumps(models[1:]),
            "LLM_TIMEOUT_SECONDS": str(options.timeout),
            "RATE_LIMIT_PER_IP": "100000/minute",
            "RATE_LIMIT_PER_ORG": "100000/minute",
            "RATE_LIMIT_PER_SESSION": "100000/minute",
        }
        setup = (
            "from app.db.base import Base; import app.models; "
            "from app.db.session import engine; Base.metadata.create_all(engine)"
        )
        subprocess.run([sys.executable, "-c", setup], env=env, check=True, capture_output=True)
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(options.port),
             "--log-level", "critical"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            return {"scenario": name, **_run(base, provider, options)}
        finally:
            server.terminate()
            server.wait(20)


def _run(base: str, provider: FakeProvider, options) -> dict:
    client = httpx.Client(base_url=base, timeout=120)
    for _ in range(120):
        try:
            client.get("/health")
            break
        except httpx.TransportError:
            time.sleep(0.5)
    account = {"email": f"{uuid.uuid4().hex}@example.com", "password": "testpass123", "organization_name": "O"}
    token = client.post("/api/v1/auth/register", json=account).json()["access_token"]
    owner = {"Authorization": f"Bearer {token}"}
    bot = client.post("/api/v1/chatbots", json={"name": "Bot"}, headers=owner).json()["id"]

    answers, checks, stop = [], [], time.monotonic() + options.seconds

    def visitor(number: int):
        with httpx.Client(base_url=base, timeout=120) as mine:
            session = mine.post("/api/v1/widget/sessions", json={"chatbot_id": bot}).json()
            headers = {"Authorization": f"Bearer {session['token']}"}
            while time.monotonic() < stop:
                started = time.perf_counter()
                body = {"content": f"Question {number}"}
                reply = mine.post("/api/v1/widget/messages", json=body, headers=headers)
                text = reply.json().get("reply", "")
                kind = "answered" if text.startswith("answer from") else (
                    f"{reply.status_code} {reply.json().get('code', 'apology as an answer')}"
                )
                answers.append((kind, time.perf_counter() - started))
                if reply.status_code != 200:
                    time.sleep(1)

    threads = [threading.Thread(target=visitor, args=(i,)) for i in range(options.visitors)]
    for thread in threads:
        thread.start()
    time.sleep(1)
    while time.monotonic() < stop:
        started = time.perf_counter()
        client.get("/api/v1/auth/me", headers=owner)
        checks.append(time.perf_counter() - started)
        time.sleep(0.1)
    for thread in threads:
        thread.join()
    waits = [seconds for _, seconds in answers]
    return {
        "visitors": options.visitors,
        "outcomes": dict(Counter(kind for kind, _ in answers)),
        "answer_seconds": {"median": round(statistics.median(waits), 2), "max": round(max(waits), 2)},
        "other_request_seconds": {
            "median": round(statistics.median(checks), 3), "max": round(max(checks), 3)
        },
        "provider_calls": {name[7:]: n for name, n in sorted(provider.calls.items())},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--redis", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--visitors", type=int, default=60)
    parser.add_argument("--seconds", type=int, default=15)
    parser.add_argument("--timeout", type=float, default=3, help="for one attempt at one model")
    parser.add_argument("--port", type=int, default=8123)
    chosen = parser.parse_args()
    for title, chain in SCENARIOS.items():
        print(json.dumps(drill(title, chain, chosen)), flush=True)
