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
| Hit rate: replies from our cache | 0% | 0% | 14.4% | 20.7% |
| Cost of 400,000 questions a month | $648 | $111 (−83%) | $95 (−85%) | $87 (−87%) |
| Typical wait (p50) | 0.59 s | 0.65 s (+11%) | 0.63 s (+8%) | 0.62 s (+6%) |
| Slow replies (p95) | 0.97 s | 1.13 s (+17%) | 1.11 s (+15%) | 1.11 s (+14%) |
| Wrong replies from our cache | 0 | 0 | 4 of 144 | 4 of 207 |
| Replies that leaked a customer's details | 0 | 0 | 0 | 0 |

**Caching made this assistant much cheaper, not faster.** The prefix cache does most of the saving
and adds about 0.08 s to a typical reply. That was measured side by side on 200 questions, because
the first column here was recorded 40 minutes before the others.

All four wrong replies are one mistyped question, reused by the exact layer. The semantic layer
made none in 90. It adds about 3 ms to every question it can't answer.

**The hit rate depends on how often customers repeat themselves,** and our traffic pattern is an
assumption. Averages of five runs of 1,000 questions, with all layers on. Hits are counted; cost and
wait are estimated from the recorded replies.

| Traffic | Hit rate | Cost a month | Typical wait, against no cache |
|---|---|---|---|
| Fewer repeats | 9.6% | about $96 | about 10% longer |
| Main mix | 20.6% | about $87 | about 5% longer |
| More repeats | 37.3% | about $71 | about 2% shorter |

Each run starts with an empty cache and covers under two hours of traffic. Over a full day of the
main mix the hit rate reaches at least 33%, counting every rare question as a miss.

**Changing one word of the system prompt empties the cache.** With the change made halfway through
1,000 questions, no reply written before it was used after it, in either layer. Without the version
check, a policy change let 132 old replies through.

**[docs/dashboard.html](docs/dashboard.html) shows this run to a support lead** in plain words: what
is saved, three checks, and the most reused replies to read. Download it and open it in a browser.
It currently says not to reuse replies for real customers yet, because 4 wrong in 207 is over its 1%
limit.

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
With Docker running, `make redis` and `make dashboard` rebuild the page.

## Licence

The code is MIT, see [LICENSE](LICENSE). The questions in `data/bitext/` are adapted from Bitext's
retail dataset and stay under [CDLA-Sharing-1.0](data/bitext/LICENSE).
