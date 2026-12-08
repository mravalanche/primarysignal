"""Development-only comparison and metadata baseline regression tests."""

import json
import sys
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import ValidationError
from scripts.compare_corpus import BASELINE_NAME, development_articles, main, title_baseline
from scripts.evaluate_corpus import Corpus, Predictions, evaluate, load_corpus

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "corpus"
SYNTHETIC_CORPUS = FIXTURE_DIR / "synthetic-v1.json"
SYNTHETIC_PREDICTIONS = FIXTURE_DIR / "synthetic-perfect-predictions.json"


@pytest.mark.parametrize(
    ("snapshot", "true_pairs", "false_joins"),
    [("qwen2.5-0.5b.json", 2, 103), ("qwen2.5-1.5b.json", 1, 50)],
)
def test_frozen_pilot_predictions_replay(snapshot: str, true_pairs: int, false_joins: int) -> None:
    corpus = load_corpus(FIXTURE_DIR / "pilot-v1.json")
    predictions = Predictions.model_validate_json(
        (FIXTURE_DIR / "pilot-results" / snapshot).read_bytes()
    )

    assert corpus.selection.kind == "public_pilot"
    assert len(corpus.articles) == 15
    metrics = evaluate(corpus, predictions, split="development")["development"]
    assert metrics["true_pairs"] == true_pairs
    assert len(metrics["false_joins"]) == false_joins


def test_baseline_groups_only_matching_metadata_keys() -> None:
    corpus = load_corpus(SYNTHETIC_CORPUS)
    articles = development_articles(corpus)
    titles = [
        "Vendor publishes advisory CVE-2030-0134",
        "Authority issues CVE-2030-0134 notice",
        "Product—update",
        "PRODUCT update!",
    ]
    edited = [
        article.model_copy(update={"title": title})
        for article, title in zip(articles, titles, strict=True)
    ]

    assignments = title_baseline(corpus.corpus_id, edited).assignments
    assert assignments == {
        "a1": "cve:cve-2030-0134",
        "a2": "cve:cve-2030-0134",
        "a3": "title:product update",
        "a4": "title:product update",
    }
    assert title_baseline(corpus.corpus_id, edited[::-1]).assignments == assignments


def test_compare_reports_candidate_metrics_with_no_invented_inference_time(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    corpus = load_corpus(SYNTHETIC_CORPUS)
    perfect = Predictions.model_validate_json(SYNTHETIC_PREDICTIONS.read_bytes())
    dev_assignments = {
        article.id: perfect.assignments[article.id] for article in development_articles(corpus)
    }
    candidate = tmp_path / "candidate.json"
    candidate.write_text(
        perfect.model_copy(update={"assignments": dev_assignments}).model_dump_json(),
        encoding="utf-8",
    )
    baseline = tmp_path / "baseline.json"
    input_metadata = tmp_path / "input.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "compare_corpus",
            str(SYNTHETIC_CORPUS),
            "--candidate",
            f"perfect={candidate}",
            "--write-baseline",
            str(baseline),
            "--write-input",
            str(input_metadata),
        ],
    )

    main()

    report = json.loads(capsys.readouterr().out)
    assert report["split"] == "development"
    assert report["corpus_sha256"] == sha256(SYNTHETIC_CORPUS.read_bytes()).hexdigest()
    assert report["article_count"] == 4
    local, imported = report["runs"]
    assert local["name"] == BASELINE_NAME
    assert local["inference"]["wall_seconds"] >= 0
    assert local["predictions_sha256"] == sha256(baseline.read_bytes()).hexdigest()
    assert imported["metrics"]["precision"] == 1.0
    assert imported["metrics"]["recall"] == 1.0
    assert imported["metrics"]["false_joins"] == []
    assert imported["inference"] is None
    assert imported["scoring"]["process_cpu_seconds"] >= 0

    exported = json.loads(input_metadata.read_text(encoding="utf-8"))
    assert set(exported) == {"schema_version", "corpus_id", "articles"}
    assert {article["id"] for article in exported["articles"]} == dev_assignments.keys()
    assert all(
        "article_ids" not in article and "signals" not in article
        for article in exported["articles"]
    )


def test_compare_rejects_predictions_that_include_blind_articles(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["compare_corpus", str(SYNTHETIC_CORPUS), "--candidate", f"all={SYNTHETIC_PREDICTIONS}"],
    )
    with pytest.raises(SystemExit) as error:
        main()

    assert error.value.code == 2
    assert "assign each development article exactly once" in capsys.readouterr().err


def test_compare_rejects_duplicate_article_keys(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    corpus = load_corpus(SYNTHETIC_CORPUS)
    candidate = tmp_path / "duplicate.json"
    candidate.write_text(
        '{"schema_version":1,"corpus_id":'
        + json.dumps(corpus.corpus_id)
        + ',"assignments":{"a1":"1","a1":"2","a2":"2","a3":"3","a4":"4"}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys, "argv", ["compare_corpus", str(SYNTHETIC_CORPUS), "--candidate", f"bad={candidate}"]
    )

    with pytest.raises(SystemExit) as error:
        main()

    assert error.value.code == 2
    assert "duplicate JSON key" in capsys.readouterr().err


def test_public_pilot_requires_frozen_development_only_selection() -> None:
    corpus = load_corpus(SYNTHETIC_CORPUS)
    data = corpus.model_dump(mode="json")
    data["selection"]["kind"] = "public_pilot"
    data["selection"]["frozen"] = True
    with pytest.raises(ValidationError, match="must be frozen and development-only"):
        Corpus.model_validate(data)
    data["articles"] = [
        article for article in data["articles"] if article["split"] == "development"
    ]
    data["stories"] = [story for story in data["stories"] if story["split"] == "development"]
    article_ids = {article["id"] for article in data["articles"]}
    data["non_merges"] = [
        pair
        for pair in data["non_merges"]
        if {pair["left_article_id"], pair["right_article_id"]} <= article_ids
    ]
    assert Corpus.model_validate(data).selection.kind == "public_pilot"

    data["selection"]["frozen"] = False
    with pytest.raises(ValidationError, match="must be frozen and development-only"):
        Corpus.model_validate(data)
