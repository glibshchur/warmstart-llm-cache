# Warmstart: LLM caching for an ecommerce support assistant

> The store, its customers, their questions and how often they repeat are synthetic. The model's
> replies, prices and speeds are real, but nothing here has run in production.

Three cache layers for a support assistant, and the tests that decide which of them to trust. Built
with Python, Gemini, Redis (including its vector search) and a small local embedding model.

**Problem.** A store's support assistant answers 400,000 questions a month. Many are the same few
questions in different words, and each one pays full price for a new reply. A cache can fix that,
but a careless one gives a customer the wrong answer, or somebody else's.

**Result.** Over 1,000 replayed questions, the three layers cut the monthly bill from $648 to $99.
The provider's own prefix cache does nearly all of it: $537. Reusing saved replies answered 10% of
questions and saved about $12 more. None of those 104 replies was wrong, and none of 2,029 in a
bigger test. No customer's details reached anyone else. Replies got about 9% slower, not faster.

**Recommendation.** Turn on the prefix cache now: every reply is still written fresh, so none can
reach the wrong customer. Reusing replies passed our 1% limit on made-up questions, but it earns
its place on speed for one customer in ten, not on money. Run it first in
[shadow mode](#shadow-mode): measured on real questions, never shown to customers. Why, and what to
measure, is in [docs/TRADEOFF.md](docs/TRADEOFF.md).

![The report for a support lead: the bill falls by 83% with the discount alone, all three checks
pass, the cost of each step, and how reuse grows over 1,000 questions](docs/images/dashboard.png)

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

1,000 questions to Gemini 3.5 Flash-Lite, recorded 2026-12-23. Each column adds a layer. Changes
are against no cache ([results](results/2026-12-24-layers.json)).

| | No cache | Prefix cache | + exact match | + match by meaning |
|---|---|---|---|---|
| Hit rate: replies reused | 0% | 0% | 6.0% | 10.4% |
| Cost of 400,000 questions a month | $648 | $111 (−83%) | $104 (−84%) | **$99 (−85%)** |
| Typical wait (p50) | 0.59 s | 0.65 s (+11%) | 0.64 s (+9%) | 0.64 s (+9%) |
| Slow replies (p95) | 0.97 s | 1.13 s (+17%) | 1.13 s (+17%) | 1.13 s (+17%) |
| Wrong replies reused | 0 | 0 | 0 of 60 | 0 of 104 |
| Replies that leaked a customer's details | 0 | 0 | 0 | 0 |

- **The wait.** The first column was recorded about 40 minutes before the others. Measured side by
  side on 200 questions, the prefix cache adds about 0.08 s to a typical reply
  ([results](results/2026-12-23-prefix.json)).
- **The bill.** Gemini gives some of this discount without being asked, and we blocked that to get
  a clean "before". Against its automatic discount, the prefix cache saves about 81% instead of
  83%.
- **The wrong replies.** An earlier version reused twice as many replies, 207, and got 4 wrong
  ([results](results/2026-12-23-layers.json)). All four were one mistyped personal question. Now a
  reply is shared only when we are sure the question is general, which costs half the hits.

### How often customers repeat themselves

This decides the hit rate, and our pattern is an assumption, so there are three. Each figure is the
average of five runs of 1,000 questions with every layer on. Hits are counted. Cost and wait are
estimated from the recorded replies ([results](results/2026-12-24-mixes.json)).

| Traffic | Hit rate | Cost a month | Typical wait, against no cache |
|---|---|---|---|
| Fewer repeats | 4.9% | about $101 | about 11% longer |
| Main pattern | 9.9% | about $99 | about 9% longer |
| More repeats | 15.2% | about $97 | about 7% longer |

Each run starts empty and covers under two hours of traffic. Over a full day of the main pattern
the hit rate reaches at least 16%, counting every rare question as a miss. No reply was wrong in
any of these runs.

### How strict a match has to be

![Share of matches by meaning that got the right reply, at similarity scores from 0.60 to 0.98. The
score alone is right 59% of the time at 0.92 and never above 75%. With the details check it is right
every time](docs/images/precision-curve.svg)

A similarity score measures the topic, and our answers turn on one word: "taller" or "heavier",
"can" or "can't". So a match must also agree on every product, number, "not" and action. That check
does most of the work, and it costs hits: 8% of questions instead of 23%
([results](results/2026-12-23-curve-test.json)). This measures matching by itself, before the
sharing gate below.

### Where the wait comes from

Mostly from two places, and neither is the length of the reply
([results](results/2026-12-25-speed.json)).

- **Before the first word.** A typical reply is 25 tokens, which take about 55 ms to write. The
  other 600 ms or so pass before that. So shorter replies, or showing words as they are written,
  would save very little here.
- **Asking twice.** When a personal question slips past the rules, the model says it needs the
  customer's record and is asked again. That was 46 questions in 1,000, and 42 of the 50 slowest.

Some of those plainly need the record: "I want to find my package, could I get some help?" asks how
the customer's own thing stands. Sending the record with the first call makes it one call, not two.
With all three layers on:

| | Typical wait (p50) | Slow replies (p95) | Cost a month |
|---|---|---|---|
| Asked again when the model needs the record | 0.64 s | 1.13 s | $99 |
| **Record sent at once, when it is plainly needed** | 0.64 s | **1.03 s (−9%)** | $98 |

- **It is a small gain, and it's free.** It applied to 8 questions in 1,000, and all of them did need
  the record. With 95% confidence the drop is between 1% and 15%. The table at the top leaves it out.
- **It isn't always right.** Of unseen questions the rules had missed, it sent the record for 45 of 85
  personal ones, and by mistake for 18 of 173 hard general ones. Those replies can get worse. With a
  record in view, "I got it over 60 days ago, can I return it?" was once answered about the customer's
  last order, without the rule. That is why it isn't done for every unsure question.

## Shadow mode

Every customer gets a fresh reply. Afterwards, in the background, the cache notes what it would have
sent instead, and a person compares the two. On the 1,000 recorded questions
([results](results/2026-12-25-shadow.json)):

- No customer was given a saved reply, and nobody waited longer.
- It named 104 replies that would have been reused: the same 104, from the same saved replies, as
  the live cache reused.
- Those are 66 different cases. That is too few to prove anything, so `make shadow-score` says no
  until about 300 have been read with no mistake, or 800 with at most 3, and none needed a
  customer's record.

If the cache breaks, falls behind or can't write its log, that is counted and the customer never
notices. Only questions we would share are written down, never who asked. The gate isn't perfect, so
keep the log private and delete it once it has been read.

## How it works

```mermaid
flowchart TD
    Q["Customer's question"] --> R{"Rules: is it about<br/>their own order or account?"}
    R -- "yes" --> P["Model, with the customer's record.<br/>Never saved"]
    R -- "no" --> K{"Gate: are we sure<br/>it is general?"}
    K -- "yes" --> E{"Exact match<br/>in Redis?"}
    K -- "not sure" --> N["Model, without any record.<br/>Never saved"]
    N -- "says it needs<br/>the record" --> P
    E -- "hit" --> S["Saved reply"]
    E -- "miss" --> M{"Same meaning and<br/>same details?"}
    M -- "hit" --> S
    M -- "miss" --> G["Model, without any record"]
    G -- "says it needs<br/>the record" --> P
    G -- "answers" --> W["Save the reply for a day,<br/>then send it"]
    C[("Provider's prefix cache:<br/>policies and catalogue")] -.-> P
    C -.-> G
    C -.-> N
```

- **Personal questions stay out.** Putting the customer's tier in the key isn't enough, because two
  customers in the same tier can both ask "where is my order?". So the shared cache never holds a
  reply written from a customer's record. Rules decide first, and the model is a second check:
  without a record it must say it needs one instead of guessing.
- **When unsure, nothing is shared.** Rules can't list every way to ask about an order, and on
  realistic chat they missed 28% of personal questions. So a second gate asks the opposite: is this
  clearly a request for a rule or a way to do something, in words we know? A typo counts as a word
  we don't know. If the answer is no, the reply is written fresh and not saved. A needless fresh
  reply costs about $0.0003.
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
  switched off, a policy change let 61 old replies through
  ([results](results/2026-12-24-invalidation.json)).
- [x] No reply written from one customer's record reached another, in every replay
- [x] Personal questions stay out of the shared cache: 1 of 300 got through on questions written by
  someone who hadn't seen the rules, and scored after the gate was frozen. The rules alone let 85
  through ([results](results/2026-12-24-sharing.json)). An older unseen set was worse, 2 of 70. A
  first version of the gate let 9 of 200 through, which was too many. Those questions were moved to
  tuning, and new ones written.
- [x] Typos rarely fool the gate: 3 of 400 mistyped personal questions got through, which is under 2%
  with 95% confidence. That only just passes, since 3 was the most we allowed. The version before
  let 6 through. The questions were new, and the limit was committed before they were scored.
- [x] All reuse together is wrong less than 1% of the time. In 20 new runs of 1,000 questions, none
  of 851 different cases was wrong, which is under 0.4% with 95% confidence
  ([results](results/2026-12-24-proof.json)). The size and the pass mark were committed before the
  run. The version before had 2 wrong of 870 on the same runs, both typed with "m" for "my". That is
  the mistake we then fixed, so the typo test above is the fairer check of the fix. Replies were
  checked against our own answer key.

**Not proven:** that any of this holds for real customers. The questions are made up, and the
bigger test draws on the same bank of them. Shadow mode is built, but it has only seen
recorded questions. Running it on real ones is what would settle it.

## All commands

```bash
make test           # the test suite; no key (Redis tests are skipped if Redis isn't running)
make replay         # one perfect cache and several broken ones: does the test catch them?
make router         # how well the rules spot personal questions
make sharing        # do personal questions stay out of the shared cache?
make proof          # are fewer than 1 in 100 reused replies wrong?

make curve          # how often a match by meaning is right, at each threshold
make chart          # redraw the precision curve
make layers         # every combination of layers, on the recorded replies
make mixes          # three traffic patterns, about a minute and a half
make shadow         # what would be reused, with every customer still getting a fresh reply
make speed          # where the wait comes from, and what one call instead of two saves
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
