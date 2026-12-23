# Warmstart: LLM caching for an ecommerce support assistant

> The store, its customers, their questions and how often they repeat are synthetic. The model's
> replies, prices and speeds are real, but nothing here has run in production.

Three cache layers for a support assistant, and the tests that decide which of them to trust. Built
with Python, Gemini, Redis (including its vector search) and a small local embedding model.

**Problem.** A store's support assistant answers 400,000 questions a month. Many are the same few
questions in different words, and each one pays full price for a new reply. A cache can fix that,
but a careless one gives a customer the wrong answer, or somebody else's.

**Result.** Over 1,000 replayed questions, the three layers cut the monthly bill from $648 to $87.
The provider's own prefix cache does nearly all of it: $537. Reusing saved replies answered 21% of
questions but saved only $24 more, and 4 of those 207 replies were wrong. No customer's details
reached anyone else. Replies got about 6% slower, not faster.

**Recommendation.** Turn on the prefix cache now: every reply is still written fresh, so none can
reach the wrong customer. Hold back the two layers that reuse replies until personal questions are
caught more reliably. First run them in shadow mode, which is still to be built: measured on real
questions, never shown to customers. Why, and what to measure, is in
[docs/TRADEOFF.md](docs/TRADEOFF.md).

![The report for a support lead: the bill falls by 83% with the provider discount alone, a warning
not to reuse replies for real customers yet, three checks of which wrong replies needs attention,
the cost of each step, and how reuse grows over 1,000 questions](docs/images/dashboard.png)

This is the report a support lead gets. It is one file,
[docs/dashboard.html](docs/dashboard.html): download it and open it in a browser.

## Try it in five minutes, no API key

Every model reply is recorded in the repo, so all the results can be rebuilt without calling Gemini.
You need git, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
git clone https://github.com/glibshchur/warmstart-llm-cache.git
cd warmstart-llm-cache
make install      # Python 3.12 and dependencies
make redis        # Redis in Docker, on port 6390
make layers       # 1,000 recorded questions through every layer
make dashboard    # rebuild docs/dashboard.html
```

The first run downloads the 64 MB embedding model.

## Results

1,000 questions to Gemini 3.5 Flash-Lite, 2026-12-23. Each column adds a layer. Changes are against
no cache ([results](results/2026-12-23-layers.json)).

| | No cache | Prefix cache | + exact match | + match by meaning |
|---|---|---|---|---|
| Hit rate: replies reused | 0% | 0% | 14.4% | 20.7% |
| Cost of 400,000 questions a month | $648 | $111 (−83%) | $95 (−85%) | **$87 (−87%)** |
| Typical wait (p50) | 0.59 s | 0.65 s (+11%) | 0.63 s (+8%) | 0.62 s (+6%) |
| Slow replies (p95) | 0.97 s | 1.13 s (+17%) | 1.11 s (+15%) | 1.11 s (+14%) |
| Wrong replies reused | 0 | 0 | 4 of 144 | 4 of 207 |
| Replies that leaked a customer's details | 0 | 0 | 0 | 0 |

- **The wait.** The first column was recorded about 40 minutes before the others. Measured side by
  side on 200 questions, the prefix cache adds about 0.08 s to a typical reply
  ([results](results/2026-12-23-prefix.json)).
- **The bill.** Gemini gives some of this discount without being asked, and we blocked that to get
  a clean "before". Against its automatic discount, the prefix cache saves about 81% instead of
  83%.
- **The wrong replies.** All four are one mistyped personal question, reused word for word by the
  exact layer. Matching by meaning made none in 90.

### How often customers repeat themselves

This decides the hit rate, and our pattern is an assumption, so there are three. Each figure is the
average of five runs of 1,000 questions with every layer on. Hits are counted. Cost and wait are
estimated from the recorded replies ([results](results/2026-12-23-mixes.json)).

| Traffic | Hit rate | Cost a month | Typical wait, against no cache |
|---|---|---|---|
| Fewer repeats | 9.6% | about $96 | about 10% longer |
| Main pattern | 20.6% | about $87 | about 5% longer |
| More repeats | 37.3% | about $71 | about 2% shorter |

Each run starts empty and covers under two hours of traffic. Over a full day of the main pattern
the hit rate reaches at least 33%, counting every rare question as a miss.

### How strict a match has to be

![Share of matches by meaning that got the right reply, at similarity scores from 0.60 to 0.98. The
score alone is right 59% of the time at 0.92 and never above 75%. With the details check it is right
every time](docs/images/precision-curve.svg)

A similarity score measures the topic, and our answers turn on one word: "taller" or "heavier",
"can" or "can't". So a match must also agree on every product, number, "not" and action. That check
does most of the work, and it costs hits: 8% of questions instead of 23%
([results](results/2026-12-23-curve-test.json)).

## How it works

```mermaid
flowchart TD
    Q["Customer's question"] --> R{"Rules: is it about<br/>their own order or account?"}
    R -- "yes" --> P["Model, with the customer's record.<br/>Never saved"]
    R -- "no" --> E{"Exact match<br/>in Redis?"}
    E -- "hit" --> S["Saved reply"]
    E -- "miss" --> M{"Same meaning and<br/>same details?"}
    M -- "hit" --> S
    M -- "miss" --> G["Model, without any record"]
    G -- "says it needs<br/>the record" --> P
    G -- "answers" --> W["Save the reply for a day,<br/>then send it"]
    C[("Provider's prefix cache:<br/>policies and catalogue")] -.-> P
    C -.-> G
```

- **Personal questions stay out.** Putting the customer's tier in the key isn't enough, because two
  customers in the same tier can both ask "where is my order?". So the shared cache never holds a
  reply written from a customer's record. Rules decide first, and the model is a second check:
  without a record it must say it needs one instead of guessing.
- **The key holds everything a reply depends on:** the model, its settings, the customer's tier, and
  fingerprints of the prompt, policies and catalogue. Changing any of them makes the old replies
  unreachable at once. Nobody has to remember to clear anything.
- **Redis can fail.** A lookup gives up after 0.1 seconds and the model answers instead.
- **The provider's discount can fail silently.** Replies stay correct and only the bill changes, so
  the report shows the share of replies that got it.

## What's verified

- [x] 1,000 questions replayed, with hit rate, cost, and typical and slow waits before and after
  (the first table)
- [x] Matches by meaning are wrong less than 1% of the time: judge models found 1 mistake in 800,
  which is under 0.6% with 95% confidence ([results](results/2026-12-23-judge.json)). This was the
  second way of asking them. The first found 8 and missed our bar, and both are kept. No person has
  checked the verdicts.
- [x] How often a match is right at ten thresholds, on questions the threshold was not tuned on (the
  chart above)
- [x] Changing one word of the system prompt halfway through leaves no old reply in use, in either
  layer. The same holds for a policy, a sold-out item and the model's settings. With the check
  switched off, a policy change let 132 old replies through
  ([results](results/2026-12-23-invalidation.json)).
- [x] No reply written from one customer's record reached another, in every replay

**Not met:** counting both layers together, 1.9% of reused replies were wrong. That is over the 1%
limit the report sets, and is why the recommendation holds them back.

## All commands

```bash
make test           # the test suite; no key (Redis tests are skipped if Redis isn't running)
make replay         # one perfect cache and several broken ones: does the test catch them?
make router         # how well the rules spot personal questions
make curve          # how often a match by meaning is right, at each threshold
make chart          # redraw the precision curve
make layers         # every combination of layers, on the recorded replies
make mixes          # three traffic patterns, about a minute and a half
make invalidation   # change something halfway and look for old replies
make judge          # score the judges' recorded verdicts again
make dashboard      # rebuild the support lead's report
make redis-down     # stop Redis
```

Making new recordings needs a `GEMINI_API_KEY` in `.env` and a spending limit you set yourself.
`make help` lists those commands.

## Tradeoffs

[docs/TRADEOFF.md](docs/TRADEOFF.md): where caching wins (the prefix cache pays for itself at about
2,600 questions a month and never reuses a reply), and where it doesn't (it doesn't fix slow
replies, and reusing replies saves about three cents for each wrong one at a 1% error rate).

More detail: [every decision and what was given up](docs/BUILD-PLAN.md), and
[where each question and label comes from](docs/DATASET.md).

## License

The code is MIT, see [LICENSE](LICENSE). The questions in `data/bitext/` are adapted from Bitext's
retail dataset and stay under [CDLA-Sharing-1.0](data/bitext/LICENSE).
