# Warmstart: LLM caching for an ecommerce support assistant

**Problem.** A store's support assistant answers 400,000 questions a month. Many are the same
few questions in different words, and each one pays full price for a model to answer again. A
cache fixes that, but a careless one gives a customer the wrong answer, or somebody else's.

**Result.** The baseline and the first layer are measured. The table below fills in from committed
run records.

**Recommendation.** Pending the measurements.

> Under construction. The build order and the reasoning behind each step are in
> [docs/BUILD-PLAN.md](docs/BUILD-PLAN.md).

The store, its customers and the traffic pattern are synthetic. Nothing here has run in
production. [docs/DATASET.md](docs/DATASET.md) says where every question and label comes from.

## Results

Two of the four setups are measured: 1,000 questions to Gemini 3.5 Flash-Lite, with no cache and
with the exact-match layer.

| | No cache | Exact match |
|---|---|---|
| Replies from the cache | 0% | 14.3% |
| Cost of 1,000 questions | $1.62 | $1.39 |
| Cost of 400,000 a month | about $650 | about $560 |
| Typical wait (p50) | 0.59 s | 0.57 s |
| Slow replies (p95) | 0.97 s | 0.95 s |
| Wrong replies from the cache | 0 | 3 of 143 |

## Quick start

No API key needed.

```bash
make install
make test
make replay
```

`make replay` sends 1,000 questions through one perfect cache and several broken ones. It shows
that the test catches a bad cache; its prices and speeds are invented.

## Licence

The code is MIT, see [LICENSE](LICENSE). The questions in `data/bitext/` are adapted from Bitext's
retail dataset and stay under [CDLA-Sharing-1.0](data/bitext/LICENSE).
