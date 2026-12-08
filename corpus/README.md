# Reference corpus

This directory holds versioned labels and public metadata for evaluating story
clustering and publication rules. `synthetic-v1.json` is a small, invented fixture
that exercises the format; it is not the v1 acceptance corpus.

The fixed first collection plan is in [selection-2026-10.md](selection-2026-10.md).
The small [candidate pilot](candidate-pilot-2026-10.json) records verified public
URLs and dates from several source categories. It checks source availability;
it is neither a sampled candidate pool nor a labelled acceptance set.
The [second candidate batch](candidate-batch2-2026-10.json) adds another 15
verified public references, including three accounts of the same F5 advisory.
These remain availability candidates, not selected or labelled corpus articles.

The [M4 development pilot](pilot-v1.json) selects 15 of those references across
13 stories. The [selection and reconciliation notes](pilot-selection.md) record
the two independent agent label passes, how disagreements were resolved, and
what human review still needs to cover. Keep those stories in development.
Use the [editorial acceptance rubric](editorial-acceptance.md) to check source
primacy, synthesis, taxonomy, and evidence-backed signals alongside clustering.
Its [Dyfed-Powys evidence comparison](editorial-acceptance.md#dyfed-powys-evidence-comparison)
has separate labelled manifests for editorial review.

## Labelling guide

Follow the selection method in [the product contract](../docs/product-contract.md#reference-corpus).
Record the collection window and random seed before selecting examples. Keep a
development set and a blind acceptance set fixed before tuning thresholds or
prompts. Never move a failed acceptance example into development. Add a new
version when a settled label changes, and record why.

For each public article, record its canonical public URL, publisher, ownership
group, source category, publication time, and title. Do not store article bodies,
private feeds, operational logs, or local paths. Label each story twice, then
resolve disagreements with a recorded editorial note. Keep ambiguous pairs in
`uncertain_pairs`; do not force them into a merge or a non-merge. Record explicit
`non_merges` for similar developments that must stay separate, especially
distinct CVEs, corrections, and evolving incidents.

Each story label names a representative article. Set `primary_source_article_id`
to an article in the same story when it qualifies as primary evidence. Use
explicit `null` when the evidence set has no primary article, and explain the
choice in `primary_source_reason`. The label also records a primary topic, up to
two secondary topics, story type, typed entities, UK relevance, material updates,
and uncertainty.
A public signal must name a supporting
article, a short evidence reference or public artefact, its scope, and either
the deterministic or editor decision route. An uncertain proposed signal is
recorded with `uncertain: true` and is not an expected public signal.

`python scripts/evaluate_corpus.py corpus/synthetic-v1.json predictions.json`
checks both files and prints pairwise cluster precision and recall by split.
False joins, including explicit non-merges, are listed individually. Precision
is the priority: merging distinct stories can publish misleading claims.

Run the development comparison with the deterministic title baseline:

```sh
uv run --locked --offline python -m scripts.compare_corpus corpus/pilot-v1.json
```

Use `--write-input` to export development metadata without editorial labels.
Use `--candidate NAME=FILE` for each candidate's development predictions. The
report records corpus and prediction digests, false joins, and local scoring
time separately from model inference. See the [Docker model benchmark](pilot-model-benchmark.md)
for the first comparison and how to reproduce it.

The real acceptance set must be held out from tuning. This repository's
synthetic blind split only tests the evaluator; it does not measure product
quality. The real corpus still needs the contract's roughly 150 public articles
and 25–40 stories, source balance, difficult cases, and editorial adjudication.
