# M4 development model benchmark

This CPU-only test compares the title baseline with two small local models on
the same 15 development articles. The models receive article IDs, titles,
publishers and dates. The baseline uses IDs and titles. No article bodies,
gold labels or source evidence are sent to either model. Each model produces
one clustering response. Read the results as a test of the evaluation workflow
on two expected joins before expanding the corpus.

## Results

| Run | Pair precision | Pair recall | False joins | Explicit non-merges joined | Duration | Peak memory |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Title baseline | Undefined | 0% | 0 | 0 | 0.34 ms | 32.5 MiB |
| Qwen2.5 0.5B (`a8b0c5157701`) | 1.9% | 100% | 103 | 8 | 13.52 s | 1.25 GiB |
| Qwen2.5 1.5B (`65ec06548149`) | 2.0% | 50% | 50 | 5 | 23.43 s | 2.16 GiB |

The baseline missed both cross-source matches. The 0.5B run put all 15 articles
in one cluster. The 1.5B run produced just two clusters, with nine and six
articles. Both model outputs passed the JSON schema and failed the editorial
clustering threshold. Keep model selection open. The next development run
should test candidate-pair retrieval and conservative merging with evidence
for both articles. Score it against the baseline on a larger adjudicated set.

Replay the exact scored assignments without Ollama:

```sh
uv run --locked --offline python -m scripts.compare_corpus corpus/pilot-v1.json \
  --candidate qwen2.5-0.5b=corpus/pilot-results/qwen2.5-0.5b.json \
  --candidate qwen2.5-1.5b=corpus/pilot-results/qwen2.5-1.5b.json
```

## Reproduce the comparison

Use the models shown below with the official Ollama container. Stage the model
weights on a dedicated volume, then run inference with the volume mounted
read-only, no network access and no published port. Send requests to
`/api/generate` from a client in the same isolated network namespace. The
pilot used fresh containers, a three-CPU and 3 GiB limit, and one request per
model. The request generator fixes the prompt, seed, output schema and limits.
This run used Ollama `0.40.19` and image digest
`sha256:7e8c7ba387b11b09dcce1eff1118b1ab433564ed263434a7730c209f2ee346f4`.

```sh
uv run --locked --offline python -m scripts.pilot_model_predictions \
  corpus/pilot-v1.json --request qwen2.5:0.5b > request.json
# POST request.json to the local /api/generate endpoint and save response.json.
uv run --locked --offline python -m scripts.pilot_model_predictions \
  corpus/pilot-v1.json --response response.json > qwen-05b.json
# Repeat with qwen2.5:1.5b to produce qwen-15b.json.
uv run --locked --offline python -m scripts.compare_corpus corpus/pilot-v1.json \
  --candidate qwen2.5-0.5b=qwen-05b.json --candidate qwen2.5-1.5b=qwen-15b.json
```

The comparison command records the corpus and prediction digests and scores
each candidate separately. Record Ollama's total duration and the container's
peak cgroup memory alongside the comparison. The title baseline's peak RSS
covers the Python process and its loaded manifest, so it measures a different
resource boundary from model container memory.
