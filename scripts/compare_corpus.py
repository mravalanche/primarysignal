"""Compare a metadata-only story baseline and prediction files on the development split."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from hashlib import sha256
from pathlib import Path
from typing import TypedDict

from scripts.evaluate_corpus import (
    Article,
    Corpus,
    Metrics,
    Predictions,
    decode_predictions,
    evaluate,
)

try:
    import resource
except ImportError:
    resource = None

BASELINE_NAME = "title-baseline-v1"


class ProcessMeasurement(TypedDict):
    wall_seconds: float
    process_cpu_seconds: float
    process_peak_rss_bytes: int | None


class ComparisonRun(TypedDict):
    name: str
    source: str
    predictions_sha256: str
    metrics: Metrics
    inference: ProcessMeasurement | None
    scoring: ProcessMeasurement


def _title_key(article: Article) -> str:
    title = unicodedata.normalize("NFKC", article.title).casefold()
    cves = set(re.findall(r"\bcve-[0-9]{4}-[0-9]{4,}\b", title))
    if len(cves) == 1:
        return f"cve:{next(iter(cves))}"
    normalized_title = " ".join(re.findall(r"[^\W_]+", title))
    return f"title:{normalized_title}" if normalized_title else f"article:{article.id}"


def development_articles(corpus: Corpus) -> list[Article]:
    return sorted(
        (article for article in corpus.articles if article.split == "development"),
        key=lambda article: article.id,
    )


def title_baseline(corpus_id: str, articles: list[Article]) -> Predictions:
    """Group on a single title CVE or exact normalized title, without editorial labels."""
    assignments = {article.id: _title_key(article) for article in articles}
    return Predictions(schema_version=1, corpus_id=corpus_id, assignments=assignments)


def _measurement(wall_start: float, cpu_start: float) -> ProcessMeasurement:
    wall_seconds = time.perf_counter() - wall_start
    process_cpu_seconds = time.process_time() - cpu_start
    peak_bytes = None
    if resource is not None and sys.platform in {"linux", "darwin"}:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak_bytes = int(peak) * (1024 if sys.platform == "linux" else 1)
    return {
        "wall_seconds": wall_seconds,
        "process_cpu_seconds": process_cpu_seconds,
        "process_peak_rss_bytes": peak_bytes,
    }


def score_run(
    corpus: Corpus,
    predictions: Predictions,
    *,
    name: str,
    source: str,
    predictions_sha256: str,
    inference: ProcessMeasurement | None = None,
) -> ComparisonRun:
    wall_start, cpu_start = time.perf_counter(), time.process_time()
    metrics = evaluate(corpus, predictions, split="development")["development"]
    return {
        "name": name,
        "source": source,
        "predictions_sha256": predictions_sha256,
        "metrics": metrics,
        "inference": inference,
        "scoring": _measurement(wall_start, cpu_start),
    }


def _candidate_spec(spec: str) -> tuple[str, Path]:
    name, equals, path = spec.partition("=")
    if not equals or not name.strip() or not path or name != name.strip():
        raise argparse.ArgumentTypeError("candidate must be supplied as NAME=PATH")
    return name, Path(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument(
        "--candidate",
        type=_candidate_spec,
        action="append",
        default=[],
        metavar="NAME=PATH",
        help="score a precomputed development-only prediction file; repeat to compare candidates",
    )
    parser.add_argument("--write-baseline", type=Path, help="save the baseline assignments as JSON")
    parser.add_argument(
        "--write-input", type=Path, help="save label-free development article metadata as JSON"
    )
    args = parser.parse_args()
    candidates: list[tuple[str, Path]] = args.candidate
    names = [name for name, _ in candidates]
    if len(set(names)) != len(names) or BASELINE_NAME in names:
        parser.error(f"candidate names must be unique and cannot be {BASELINE_NAME}")
    try:
        manifest = args.corpus.read_bytes()
        corpus = Corpus.model_validate_json(manifest)
        articles = development_articles(corpus)
        if not articles:
            parser.error("corpus has no development articles")

        wall_start, cpu_start = time.perf_counter(), time.process_time()
        baseline = title_baseline(corpus.corpus_id, articles)
        baseline_measurement = _measurement(wall_start, cpu_start)
        baseline_data = (baseline.model_dump_json(indent=2) + "\n").encode("utf-8")
        runs = [
            score_run(
                corpus,
                baseline,
                name=BASELINE_NAME,
                source="local_execution",
                predictions_sha256=sha256(baseline_data).hexdigest(),
                inference=baseline_measurement,
            )
        ]
        for name, path in candidates:
            data = path.read_bytes()
            predictions = decode_predictions(data)
            runs.append(
                score_run(
                    corpus,
                    predictions,
                    name=name,
                    source="precomputed",
                    predictions_sha256=sha256(data).hexdigest(),
                )
            )
        if args.write_input is not None:
            with args.write_input.open("x", encoding="utf-8") as output:
                json.dump(
                    {
                        "schema_version": 1,
                        "corpus_id": corpus.corpus_id,
                        "articles": [article.model_dump(mode="json") for article in articles],
                    },
                    output,
                    indent=2,
                )
                output.write("\n")
        if args.write_baseline is not None:
            with args.write_baseline.open("xb") as output:
                output.write(baseline_data)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(
        json.dumps(
            {
                "report_version": 1,
                "corpus_id": corpus.corpus_id,
                "corpus_sha256": sha256(manifest).hexdigest(),
                "split": "development",
                "article_count": len(articles),
                "timing_scope": (
                    "Scoring time excludes file I/O. Inference time is measured for the local "
                    "baseline only. Peak RSS is the cumulative high-water mark for this process "
                    "where supported."
                ),
                "runs": runs,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
