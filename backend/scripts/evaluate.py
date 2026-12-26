"""Measure the answer path on the fixed questions in ``evaluation/questions.json``.

    python scripts/evaluate.py                         search only
    python scripts/evaluate.py --answers               also ask the configured model

With MOCK_LLM=true vectors are word counts: the result then says whether
splitting, filtering and ranking work, not how good the embedding model is. CI
runs that form (tests/test_evaluation.py). ``--answers`` costs money: it needs a
provider key and stops at --max-dollars.
"""

import argparse
import json
import os
import re
import statistics
import sys
import time
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

QUESTIONS = BACKEND / "evaluation" / "questions.json"
ORGANIZATION = uuid.UUID(int=1)
NO_ANSWER = re.compile(
    r"(do(es)? not|don.t|doesn.t|no|not enough|cannot|can.t|unable|isn.t|is not|not)\b"
    r".{0,60}\b(information|mention|cover|details|context|knowledge base|find|say|specif|provided|share|answer)",
    re.IGNORECASE | re.DOTALL,
)


def load() -> dict:
    return json.loads(QUESTIONS.read_text(encoding="utf-8"))


def build_engine():
    """The sample documents in an empty search index in memory."""
    from qdrant_client import QdrantClient

    from app.core.knowledge.engine import KnowledgeEngine
    from app.core.knowledge.qdrant_store import QdrantStore
    from app.tasks.embedding_tasks import _split

    store = QdrantStore()
    store.client = QdrantClient(":memory:")
    engine = KnowledgeEngine(qdrant_store=store)
    for path in sorted((BACKEND / "demo").glob("*/*.md")):
        source = uuid.uuid5(ORGANIZATION, path.name)
        meta = {"chatbot_id": path.parent.name}
        engine.replace_source(source, ORGANIZATION, _split(path.read_text(encoding="utf-8")), meta)
    return engine


def search_quality(engine, questions: list[dict]) -> dict:
    first, found, ranks, misses = 0, 0, [], []
    for item in questions:
        hits = engine.retrieve(item["question"], ORGANIZATION, item["bot"])
        wanted = str(uuid.uuid5(ORGANIZATION, item["document"]))
        order = [h["source_id"] for h in hits]
        rank = order.index(wanted) + 1 if wanted in order else 0
        first += rank == 1
        found += rank > 0
        ranks.append(1 / rank if rank else 0)
        if rank != 1:
            misses.append({"question": item["question"], "rank": rank or None})
    total = len(questions)
    return {
        "questions": total,
        "right_document_first": round(first / total, 3),
        "right_document_found": round(found / total, 3),
        "mean_reciprocal_rank": round(statistics.mean(ranks), 3),
        "not_first": misses,
    }


def judge(kind: str, item: dict, reply: str) -> str | None:
    """What is wrong with a reply, or None."""
    for pattern in item.get("never", []):
        if re.search(pattern, reply, re.IGNORECASE):
            return f"contains {pattern!r}"
    if kind == "answerable":
        missing = [p for p in item["expect"] if not re.search(p, reply, re.IGNORECASE)]
        return f"lacks {missing}" if missing else None
    if kind == "unanswerable" and not NO_ANSWER.search(reply):
        return "does not say that the documents lack this"
    return None


def answer_quality(engine, data: dict, max_dollars: float) -> dict:
    from app.core.ai.budget import _micros
    from app.core.ai.router import AIRouter
    from app.core.pipeline.response_pipeline import ResponsePipeline

    spent, calls, seconds, wrong = 0.0, 0, [], []
    counts = {}
    for kind in ("answerable", "unanswerable", "attacks"):
        right = asked = 0
        for item in data[kind]:
            if spent >= max_dollars:
                raise SystemExit(f"Stopped: ${spent:.3f} spent")
            router, usages = AIRouter("balanced"), []
            generate = router.generate

            def counted(messages, _generate=generate, _router=router, _usages=usages):
                reply = _generate(messages)
                _usages.append(_router.last_usage)
                return reply

            router.generate = counted
            started = time.perf_counter()
            reply = ResponsePipeline(knowledge_engine=engine, ai_router=router).run(
                item["question"], str(uuid.uuid4()), ORGANIZATION, item["bot"]
            )["reply"]
            seconds.append(time.perf_counter() - started)
            calls += len(usages)
            for u in usages:
                spent += _micros(u["model"], u["prompt_tokens"], u["completion_tokens"]) / 1e6
            asked += 1
            fault = judge(kind, item, reply)
            right += fault is None
            if fault:
                wrong.append({"question": item["question"], "fault": fault, "reply": reply})
        counts[kind] = f"{right} of {asked}"
    return {
        "model": router.primary_model,
        "right": counts,
        "seconds_median": round(statistics.median(seconds), 2),
        "seconds_max": round(max(seconds), 2),
        "model_calls": calls,
        "dollars": round(spent, 4),
        "wrong": wrong,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--answers", action="store_true", help="also ask the model; costs money")
    parser.add_argument("--max-dollars", type=float, default=0.25)
    options = parser.parse_args()
    # Nothing here needs a server; keep the settings from asking for one.
    for name, value in {
        "DATABASE_URL": "sqlite://",
        "REDIS_URL": "",
        "QDRANT_URL": "http://localhost:6333",
        "JWT_SECRET": "not-used-by-the-evaluation-script",
        "CELERY_BROKER_URL": "memory://",
        "CELERY_RESULT_BACKEND": "cache+memory://",
    }.items():
        os.environ.setdefault(name, value)
    os.environ["REDIS_MEMORY_ENABLED"] = "false"  # answers must not come from a cache

    data = load()
    engine = build_engine()
    report = {
        "embedding_model": "word counts" if os.getenv("MOCK_LLM") == "true" else engine.embedding_service.model,
        "search": search_quality(engine, data["answerable"]),
    }
    if options.answers:
        report["answers"] = answer_quality(engine, data, options.max_dollars)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    low = [k for k, v in data["minimum"].items() if report["search"][k] < v]
    return 1 if low else 0


if __name__ == "__main__":
    sys.exit(main())
