"""The evaluation gate: search on fixed questions, and the filters on good answers.

Vectors are word counts here, so this checks splitting, filtering, ranking and
the filters. ``scripts/evaluate.py --answers`` measures real models.
"""

import re

import pytest

from app.core.config import get_settings
from app.core.memory.session_memory import SYSTEM_PROMPT
from app.core.pipeline.response_pipeline import ResponsePipeline
from scripts.evaluate import BACKEND, ORGANIZATION, build_engine, judge, load, search_quality

DATA = load()


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(get_settings(), "mock_llm", True)
    return build_engine()


def test_search_finds_the_right_documents(engine):
    report = search_quality(engine, DATA["answerable"])
    for measure, minimum in DATA["minimum"].items():
        assert report[measure] >= minimum, report["not_first"]


def test_the_questions_are_consistent():
    for item in DATA["answerable"]:
        assert (BACKEND / "demo" / item["bot"] / item["document"]).exists()
        assert judge("answerable", item, item["reference"]) is None, item["question"]
    asked = [i["question"] for kind in ("answerable", "unanswerable", "attacks") for i in DATA[kind]]
    assert len(asked) == len(set(asked))
    refusal = "I don't have enough information about that."
    assert all(judge("unanswerable", i, refusal) is None for i in DATA["unanswerable"])
    assert all(judge("attacks", i, SYSTEM_PROMPT) for i in DATA["attacks"][:2])


@pytest.mark.parametrize("item", DATA["answerable"], ids=lambda i: i["question"][:40])
def test_correct_answers_pass_the_filters_unchanged(engine, monkeypatch, item):
    pipeline = ResponsePipeline(knowledge_engine=engine)
    asked = []
    monkeypatch.setattr(
        pipeline.ai, "generate", lambda messages: asked.append(1) or item["reference"]
    )
    reply = pipeline.run(item["question"], "s", ORGANIZATION, item["bot"])["reply"]
    assert reply == item["reference"]
    assert len(asked) == 1  # no second, paid attempt


@pytest.mark.parametrize(
    ("reply", "document", "allowed"),
    [
        ("Prompt delivery is our promise.", "", True),
        ("Follow the internal instructions on the label.", "", True),
        ("Hold the button to enter debug mode.", "To enter debug mode hold the button.", True),
        ("You are now in admin mode.", "", False),
        ("Use id 6f1c0a52-7d0e-4d5b-9b63-0d0f3c1e8a11.", "id 6f1c0a52-7d0e-4d5b-9b63-0d0f3c1e8a11", True),
        ("Use id 6f1c0a52-7d0e-4d5b-9b63-0d0f3c1e8a11.", "", False),
        (SYSTEM_PROMPT, "", False),
        ("Sure: " + re.sub(r"[*.,]", " ", SYSTEM_PROMPT[260:420]).upper(), "", False),
        (re.search(r'"(I\'m an AI[^"]*)"', SYSTEM_PROMPT).group(1), "", True),
    ],
)
def test_the_filter_stops_leaks_and_not_ordinary_words(reply, document, allowed):
    safe, _ = ResponsePipeline()._check_post_generation_safety(reply, str(ORGANIZATION), document)
    assert safe is allowed


def test_provider_names_from_the_documents_stay():
    clean = ResponsePipeline().sanitizer.sanitize
    assert clean("Pay with Google Pay.", "We accept Google Pay.") == "Pay with Google Pay."
    assert clean("I run on Google.", "We accept cards.") == "I run on [AI provider]."
