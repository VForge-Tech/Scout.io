"""Create or update the public demo organization from the files in ``demo/``.

Runs when the API starts with DEMO_ENABLED=true, and by hand:

    cd backend && python scripts/seed_public_demo.py

Running it again changes nothing unless a document changed. Only new text is
sent to the embedding provider. In the API it also runs every hour, to add up the
daily totals and to delete conversations older than a week.
"""

import logging
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.append(str(BACKEND))

from app.core.demo import DEMO_ORG_ID, DEMO_USER_ID  # noqa: E402

logger = logging.getLogger(__name__)

KEEP_CONVERSATIONS = timedelta(days=7)
TIDY_SECONDS = 3600
BOTS = {
    "customers": {
        "name": "Fernhill customer support",
        "description": "Answers shoppers from the shipping, returns, warranty and product pages.",
    },
    "staff": {
        "name": "Fernhill staff handbook",
        "description": "Answers employees from the leave and expenses policies.",
    },
}


def demo_id(name: str) -> uuid.UUID:
    """The same id on every installation, so the embed page can name its chatbot."""
    return uuid.uuid5(DEMO_ORG_ID, name)


def _write_rows(db) -> list[uuid.UUID]:
    """Bring the demo's rows in line with the files. Returns the sources to index."""
    from app.core.security.auth import hash_password
    from app.models import Chatbot, KnowledgeSource, Organization, User

    if db.get(Organization, DEMO_ORG_ID) is None:
        db.add(Organization(id=DEMO_ORG_ID, name="Fernhill Outdoor (sample shop)"))
        db.flush()
    if db.get(User, DEMO_USER_ID) is None:
        db.add(
            User(
                id=DEMO_USER_ID,
                email="visitor@demo.invalid",
                full_name="Demo visitor",
                organization_id=DEMO_ORG_ID,
                role="member",
                # Thrown away at once: this account has no password anyone knows.
                hashed_password=hash_password(uuid.uuid4().hex + uuid.uuid4().hex),
            )
        )
    to_index = []
    for folder, fields in BOTS.items():
        bot_id = demo_id(folder)
        if db.get(Chatbot, bot_id) is None:
            db.add(Chatbot(id=bot_id, organization_id=DEMO_ORG_ID, behaviour="balanced", **fields))
            db.flush()
        for path in sorted((BACKEND / "demo" / folder).glob("*.md")):
            body = path.read_text(encoding="utf-8")
            source_id = demo_id(f"{folder}/{path.name}")
            source = db.get(KnowledgeSource, source_id)
            if source is None:
                source = KnowledgeSource(
                    id=source_id,
                    organization_id=DEMO_ORG_ID,
                    chatbot_id=bot_id,
                    source_type="text",
                )
                db.add(source)
            if source.uri != body:
                source.uri = body
                source.config = {"title": body.splitlines()[0].lstrip("# ")}
                source.sync_status = "pending"
            if source.sync_status != "completed":
                to_index.append(source_id)
    return to_index


def _forget_old_conversations(db) -> int:
    from sqlalchemy import delete, select

    from app.models import ChatSession, Message

    old = select(ChatSession.id).where(
        ChatSession.organization_id == DEMO_ORG_ID,
        ChatSession.started_at < datetime.now(timezone.utc) - KEEP_CONVERSATIONS,
    )
    db.execute(delete(Message).where(Message.session_id.in_(old)))
    return db.execute(delete(ChatSession).where(ChatSession.id.in_(old))).rowcount


def seed_public_demo() -> dict:
    from app.db.session import platform_session
    from app.tasks.embedding_tasks import process_knowledge_source

    with platform_session() as db:
        to_index = _write_rows(db)
        db.commit()
    failed = 0
    for source_id in to_index:
        result = process_knowledge_source.apply(args=[str(source_id)])
        failed += result.failed() or (result.result or {}).get("status") != "completed"
    report = {"indexed": len(to_index) - failed, "failed": failed}
    logger.info("Demo ready: %s", report)
    return report


def tidy() -> int:
    """What a worker does elsewhere: the daily totals and the retention promise."""
    from app.db.session import platform_session
    from app.tasks.analytics_tasks import aggregate_daily_analytics

    today = datetime.now(timezone.utc).date()
    for day in (today - timedelta(days=1), today):
        aggregate_daily_analytics.apply(args=[day.isoformat()], throw=True)
    with platform_session() as db:
        forgotten = _forget_old_conversations(db)
        db.commit()
    return forgotten


def seed_in_background() -> threading.Thread:
    def run() -> None:
        ready = False
        while True:
            try:
                ready = ready or not seed_public_demo()["failed"]
                tidy()
            except Exception:  # noqa: BLE001
                logger.exception("The demo could not be prepared or tidied")
            time.sleep(TIDY_SECONDS)

    thread = threading.Thread(target=run, name="seed-public-demo", daemon=True)
    thread.start()
    return thread


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = seed_public_demo()
    print(result)
    sys.exit(1 if result["failed"] else 0)
