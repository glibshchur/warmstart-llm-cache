# Warmstart: LLM caching for an ecommerce support assistant

**Problem.** A store's support assistant answers 400,000 questions a month. Many are the same
few questions in different words, and each one pays full price for a model to answer again. A
cache fixes that, but a careless one gives a customer the wrong answer, or somebody else's.

**Result.** Not measured yet. The table below fills in from committed run records.

**Recommendation.** Pending the measurements.

> Under construction. The build order and the reasoning behind each step are in
> [docs/BUILD-PLAN.md](docs/BUILD-PLAN.md).

The store, its customers and the traffic pattern are synthetic. Nothing here has run in
production. [docs/DATASET.md](docs/DATASET.md) says where every question and label comes from.

## Results

_Not measured yet._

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
