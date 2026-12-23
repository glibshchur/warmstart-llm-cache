# Warmstart: LLM caching for an ecommerce support assistant

**Problem.** A store's support assistant answers 400,000 questions a month. Many are the same
few questions in different words, and each one pays full price for a model to answer again. A
cache fixes that, but a careless one gives a customer the wrong answer, or somebody else's.

**Result.** The baseline and all three layers are measured. Judge models found 1 mistake in 800
matches by meaning: under 0.6%, with 95% confidence. No person has checked their verdicts.

**Recommendation.** Pending the measurements.

> Under construction. The build order and the reasoning behind each step are in
> [docs/BUILD-PLAN.md](docs/BUILD-PLAN.md).

The store, its customers and the traffic pattern are synthetic. Nothing here has run in
production. [docs/DATASET.md](docs/DATASET.md) says where every question and label comes from.

## Results

1,000 questions to Gemini 3.5 Flash-Lite. Each column adds a layer.

| | No cache | Prefix cache | + exact match | + semantic match |
|---|---|---|---|---|
| Replies from our cache | 0% | 0% | 14.4% | 20.7% |
| Cost of 1,000 questions | $1.62 | $0.27 | $0.23 | $0.21 |
| Cost of 400,000 a month | about $650 | about $110 | about $95 | about $87 |
| Wrong replies from our cache | 0 | 0 | 4 of 144 | 4 of 207 |

All four wrong replies are one mistyped question, reused by the exact layer. The semantic layer
made none in 90. The prefix cache makes a typical reply about 0.08 s longer, measured side by side
on 200 questions. The semantic layer adds about 3 ms to every question it can't answer.

## Quick start

No API key needed.

```bash
make install
make test
make replay
make curve
```

`make replay` sends 1,000 questions through one perfect cache and several broken ones. It shows
that the test catches a bad cache; its prices and speeds are invented. `make curve`
shows how often a match by meaning is right at each threshold. It downloads a 64 MB model once.

## Licence

The code is MIT, see [LICENSE](LICENSE). The questions in `data/bitext/` are adapted from Bitext's
retail dataset and stay under [CDLA-Sharing-1.0](data/bitext/LICENSE).
