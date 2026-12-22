# Warmstart: LLM caching for an ecommerce support assistant

**Problem.** A store's support assistant answers 400,000 questions a month. Many are the same
few questions in different words, and each one pays full price for a model to answer again. A
cache fixes that, but a careless one gives a customer the wrong answer, or somebody else's.

**Result.** Not measured yet. The table below fills in from committed run records.

**Recommendation.** Pending the measurements.

> Under construction. The build order and the reasoning behind each step are in
> [docs/BUILD-PLAN.md](docs/BUILD-PLAN.md).

The store, its customers and the traffic pattern are synthetic. Nothing here has run in
production.

## Results

_Not measured yet._

## Quick start

No API key needed.

```bash
make install
make test
```

## Licence

MIT, see [LICENSE](LICENSE).
