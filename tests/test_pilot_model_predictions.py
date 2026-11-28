import json
from pathlib import Path

import pytest
from scripts.compare_corpus import development_articles
from scripts.evaluate_corpus import load_corpus
from scripts.pilot_model_predictions import build_request, parse_predictions


def test_model_request_contains_only_development_metadata() -> None:
    corpus = load_corpus(Path("corpus/synthetic-v1.json"))
    articles = development_articles(corpus)
    request = build_request("fixture", articles)
    prompt = request["prompt"]
    assert isinstance(prompt, str)
    assert json.loads(prompt) == [
        {
            "id": article.id,
            "title": article.title,
            "publisher": article.publisher,
            "date": article.published_at.date().isoformat(),
        }
        for article in articles
    ]


@pytest.mark.parametrize(
    ("content", "done_reason"),
    [
        ("{}", "length"),
        ('{"a": 1}', "stop"),
        ('{"a": 1, "b": true}', "stop"),
        ('{"a": 1, "b": 3}', "stop"),
        ('{"a": 1, "a": 1, "b": 2}', "stop"),
    ],
)
def test_model_prediction_rejects_invalid_or_incomplete_assignments(
    content: str, done_reason: str
) -> None:
    reply = json.dumps({"done": True, "done_reason": done_reason, "response": content})
    with pytest.raises(ValueError):
        parse_predictions("fixture", {"a", "b"}, reply)


def test_model_prediction_preserves_shared_cluster_labels() -> None:
    reply = json.dumps({"done": True, "done_reason": "stop", "response": '{"a": 1, "b": 1}'})
    predictions = parse_predictions("fixture", {"a", "b"}, reply)
    assert predictions.assignments == {"a": "1", "b": "1"}
