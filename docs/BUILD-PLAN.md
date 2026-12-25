# Build plan

The guiding rule: **measure before caching.** A cache that returns a wrong answer looks exactly
like one that works: fast and cheap. So the replay harness, the no-cache baseline and the
customer-leak tests exist before the layers they judge.

## Steps

| # | Step | What lands | Why it comes here | API cost (estimate) | Status |
|---|------|------------|-------------------|---------------------|--------|
| 0 | Scaffold | uv project, ruff, pytest, CI, this plan | CI is green from commit one, so every later step proves it didn't break the last one. | $0 | done |
| 1 | Store and questions | Policies, products, customers, questions labelled by the answer they need, near-twins | A cache can't be scored without an answer key. | $0 | done |
| 2 | Replay harness | Replays traffic through any cache; reports hit rate, cost, p50 and p95 latency, false hits. Tested on fake caches, including a deliberately bad one | It has to catch a bad cache before it is trusted to approve a good one. | $0 | done |
| 3 | No-cache baseline (the paid run follows step 4) | Model client, recorder, spend limit, the "before" numbers | Every saving claimed later is a difference from this run. | $4.80 spent | done |
| 4 | Router and cache key | Customer-specific questions split off; the key fields; leak tests | The leak is closed before a cache exists that could leak. | $0 | done |
| 5 | Exact-match layer | Redis, expiry, invalidation on policy, catalogue and prompt change | The simplest layer, and it settles the storage and invalidation rules the semantic layer reuses. | $0 | done |
| 6 | Prefix caching | The provider's own cache, measured from its reported token counts | It saves money with no risk of a wrong saved answer. | $0.96 spent | done |
| 7 | Semantic layer | Local embeddings, vector search, precision curve across thresholds | It has to earn its place on top of steps 5 and 6. | $0 | done |
| 8 | False hit rate | A judge model on 800 semantic hits, checked by a second judge model | Proves "under 1%" rather than asserting it. | $0 | done |
| 9 | Full run | 1,000 questions through all layers, three traffic mixes, proof that a prompt change empties the cache | The final table. | $0 | done |
| 10 | Dashboard | One page a support lead can read alone | Needs real results to show. | $0 | done |
| 11 | README and TRADEOFF | Results, diagram, recommendation | Written from finished numbers. | $0 | done |
| 12 | Sharing gate | A reply is shared only when the question is clearly general; scored on sealed questions | Steps 5 to 11 left both reuse layers over the 1% limit, because of personal questions the router let through. | $0 | done |
| 13 | Bigger test | 20 new runs of 1,000 questions, pass mark committed first | 107 reused replies are too few to show that under 1% are wrong. | $0 | done |
| 14 | Typo fix | The gate stops reading typos as known words; scored on 400 new mistyped personal questions | Step 13's only wrong replies came from typos. | $0 | done |
| 15 | Shadow mode | Notes what would be reused while every customer gets a fresh reply; checked against the live cache | Real questions are the only proof left to get, and this gets it without risk. | $0 | done |
| 16 | Slow replies | Where the wait comes from, and one call instead of two where the record is plainly needed | Caching left the slow end 17% worse. | $0 | done |

The paid runs are finished: $5.77 in all. Every step from 7 on works from the replies they recorded,
so it costs nothing and anyone can repeat it without a key.

## What must be true at the end

- 1,000 questions replayed, with hit rate, cost change, and p50 and p95 latency change in one table.
- The false hit rate, measured by a judge model on a sample of semantic hits, is under 1%.
- A precision curve across similarity thresholds.
- Proof that changing the system prompt empties the cache.
- Three layers: exact, semantic and provider prefix caching.
- Entries expire, and are invalidated by a catalogue reindex, a policy change or a prompt change.
- A dashboard a support lead can read without help.

## Decisions

Each entry: what was chosen, what was given up, and what would change the decision.

**Python 3.12 with uv.** The embedding and evaluation tools are Python-first, and uv locks exact
versions so CI tests what was committed. Given up: TypeScript. Would change if this had to live
inside a Node storefront.

**Gemini 3.5 Flash-Lite answers.** It is a realistic price for simple support questions ($0.30 in,
$2.50 out per million tokens). Given up, against the first plan of another provider:

- A provider cache that starts at 512 tokens. Gemini's starts at 4,096. Our prompt is 4,795, so it
  qualifies, but trimming about 700 tokens would silently switch it off.
- A guaranteed discount by default. Gemini's automatic cache promises nothing; a cache created by
  hand does, for a small storage fee. Step 6 compares the two.

(Provider docs checked 2026-12-23.)

**The baseline breaks Gemini's cache on purpose (step 3).** Gemini reuses the start of recent
prompts by itself and has no off switch, so a plain "no cache" run would already hold a discount.
Each baseline prompt starts with a random marker, and the run stops if any cached token is
reported. Given up: about 25 extra tokens a question, well under 1% of the cost.

**Replies are recorded once and replayed for free (step 3).** Later steps reuse the same replies,
prices and times, so two caches are compared on identical answers. A question that comes up three
times is recorded three times, because the spread in speed is part of p95. Given up: seeing the
provider slow down or speed up between runs, so step 6 repeats part of the baseline to check.

**Today's date stays out of the shared prompt (step 3).** A provider can only reuse the start of a
prompt. A date at the top would empty that cache every night, so it goes with the customer record.

**Customer questions never touch the shared cache.** Putting the customer's tier in the key is not
enough: two customers in the same tier can both ask "where is my order?". So those questions take
a separate route that is not cached, and the shared route never receives customer data. A routing
mistake then gives a generic answer, not somebody else's order. An unsure router skips the cache.
Given up: hits on repeat questions from the same customer. Would change if those turned out to be
common, and then only with a cache scoped to one customer.

**Two checks, because the first one isn't good enough (step 4).** Rules decide the route before the
cache, in about 0.06 ms. On questions they were not tuned on, they miss a lot:

| Unseen questions | Personal | Missed | General | Wrongly kept out |
|---|---|---|---|---|
| Store questions | 464 | 48 (10%) | 2,671 | 14 (0.5%) |
| Product questions | 0 | - | 1,018 | 0 |
| Hard ones, written without sight of the rules | 70 | 28 (40%) | 70 | 10 (14%) |

On the hard ones used for tuning the same rules missed 3 of 70, so that score was mostly
memorizing. A missed question is not a leak, because the model gets it without the record. The
model is told to answer NEEDS_RECORD in that case. The question is then asked again with the
record, and nothing is saved. Together the two checks missed 8 of the 70 unseen hard questions
(under 20%, with 95% confidence). In the baseline traffic the model caught 45 of the router's 50
misses.

**The code word goes only where it's needed (step 3).** The first baseline run explained
NEEDS_RECORD in the shared rules. The model then used it with the record in front of it, and 124 of
1,000 customers would have been shown a code word. Asking it more firmly helped only partly. Now
only a message without a record mentions it, and the code swaps in a plain sentence if it ever comes
back anyway. The four wordings compared are in `results/2026-12-23-prompt-wording.json`. Given up:
about 130 tokens on each general question, sent after the part a provider can cache, and some of the
second check. With the first wording the two checks missed 3 of 70, not 8. That wording also
sent 40 general questions in 1,000 the long way round, against 2 now.

**Four calls at a time (step 3).** Eight at once slowed the same questions by about 15%, four by
about 7%, on 32 calls each. Every cache is compared on the same recorded times, so this shifts the
"before" speed slightly and not the comparison.

**A p95 change under about 10% is noise (step 3).** Two baseline runs about 35 minutes apart gave a
p50 of 0.58 and 0.59 seconds, but a p95 of 1.08 and 0.97. Nothing but a little prompt wording
differed. So only a clearly larger change in p95 is reported as one.

**The baseline model makes mistakes of its own (step 3).** Of 577 general replies with a number in
the answer key, 532 held every one of them. Most of the other 45 were shorter answers, but some were
wrong: the Aldous dining chair got the armchair's width. A cache repeats such a mistake to everyone
who asks. That is a fault of the model, not a false hit, so step 8 has to count the two apart.

What is still open: a missed question could match a saved general reply in the semantic layer. Step
7 computes an embedding of every question anyway, so it will try using that to route as well. The
unseen questions have been scored once and not read.

**A leak means a reply written from someone's record (step 4).** The harness used to call any reused
reply to a personal question a leak. If the model never saw a record there is nothing private in
it. It is still a wrong reply, and counts against the 1% target.

**Versions in the key are fingerprints of the content.** The key holds the model, its settings,
the customer tier, and the prompt, policy and catalogue versions. (The assistant has no tools; if it
gets any, their definitions belong in the key too.) Each version is a hash
of the text itself, so nobody can forget to bump a number. Given up: keeping answers that a small
edit didn't affect. Any change empties everything that depended on it.

**Automatic or explicit prefix cache: decided by a rule set before the run (step 6).** Gemini gives
the same 90% discount either way. The automatic cache needs no code and no rent but promises
nothing. The explicit one is guaranteed while we rent it, about $3.50 a month. So the automatic one
is used only if it remembers at least 95% of the time at the pace of real traffic, one question
every 6.5 seconds. A fast test would flatter it. Given up with the explicit one: Gemini 4 models,
which only have the automatic kind, and about a hundred lines that create, renew and replace it.

**The explicit prefix cache is used: far cheaper, slightly slower (step 6).** 200 questions, each
asked all three ways in rotating blocks:

| | None | Automatic | Explicit |
|---|---|---|---|
| Replies that got the discount | 0% | 35% | 100% |
| Cost of 1,000 questions | $1.54 | $1.27 | $0.25 |
| Typical wait (p50) | 0.58 s | 0.60 s | 0.66 s |
| Slow replies (p95) | 0.84 s | 0.89 s | 1.00 s |

At the pace of real traffic the automatic kind remembered only 24% of the time, and then only about
60% of the instructions. The rule asked for 95%, so explicit it is.

The explicit cache adds about 76 ms to a typical reply. It was slower in all ten blocks. With 95%
confidence the p50 is 9% to 19% higher and the p95 8% to 52% higher. We expected it to be faster.
Given up: that time, for a bill of $111 a month instead of $648, rent included. Would change if a
tenth of a second mattered more than $540 a month.

**This leaves little money for the other layers to save (step 6).** On its own the exact layer
saves $91 a month. On top of the prefix cache it saves $17, because a model call now costs so
little. The semantic layer has to be judged against that, with its risk of wrong replies.

**Explicit caches need Google's beta interface (step 6).** The stable one, which its library uses by
default, answers with an empty 404. Our code then sent the full prompt, as designed, so nothing
looked wrong. A one-call check before the paid run found it. A test now covers it, and the run
stops itself if the discount isn't arriving.

**The provider cache can fail without anyone noticing, except on the bill (step 6).** If it can't be
created, has run out or has vanished, the instructions are sent in full. Given up: a loud error. So
the share of replies that got the discount has to be on the dashboard.

**A similarity score alone is not safe here (step 7).** Each question becomes 384 numbers, and
similar questions get similar numbers. That measures the topic. Our answers turn on one word:
"which is taller, A or B?" and "which is heavier, A or B?" score 0.97 out of 1. On the unseen
questions, with five runs of 1,000:

| Threshold | Score alone: hits | right | With the details check: hits | right |
|---|---|---|---|---|
| 0.98 | 2.2% | 72% | 1.3% | 100% |
| 0.94 | 14.5% | 66% | 6.1% | 100% |
| **0.92** | 23.1% | 59% | **8.3%** | **100%** (413 of 413, 284 different pairs) |
| 0.90 | 31.5% | 54% | 9.6% | 100% |
| 0.80 | 60.0% | 41% | 13.1% | 100% |

So a match also has to agree on every detail: product, numbers, "not", the action, what is being
asked. A word nobody has listed counts as a difference. Given up: most real paraphrases. It reuses
none of the 12 near-twin pairs that do share an answer, so it matches rewordings, not new ways of
putting things. Not tried: a short second model call to confirm each match. It would be cheap and
might allow more matches, but the customer would wait for it, and the short wait is this layer's
main benefit.

**The details check does the work, the score is a second opinion (step 7).** Down to 0.60 the check
alone let through one wrong pair on the tuning questions and none on the unseen ones. The threshold
is 0.92 because that one scored 0.89. Lowering it now would be tuning on the test set. The labels
are our own, and the same person wrote the word lists and many of the questions, so step 8 has a
judge look at the actual replies.

**Telling personal questions by their meaning was tried and dropped (step 7).** Comparing with
labelled examples caught 34 of 70 hard personal questions and wrongly blocked 17 of 70 general ones.
The numbers capture the topic, not whose order it is. The rules and the model's NEEDS_RECORD stay.
Known gap: the one mistyped question above is still reused.

**The semantic layer saves little money (step 7).** On top of the other two it lifts replies from
our cache from 14.4% to 20.7% and saves another $7 a month. Those customers wait about 4 ms instead
of 0.6 seconds. Everyone else waits 3 ms longer. It adds a 64 MB model and word lists that need
care when the store sells something new. At this volume, on this model, that is a close call.

**Redis does the vector search (step 7).** It is built into Redis 8, so there is no second database.
The versions, tier and details are part of the group a reply is filed under, so a search can't even
see a reply from another group. Would change if groups grew to many thousands of replies.

**The size and the pass mark come before the result (step 13).** 20 new runs of 1,000 questions,
with seeds 1000 to 1019. Each different pair of saved question and new question counts once. It
passes if no customer's details reach another, and if the highest error rate that fits the result,
with 95% confidence, is under 1%. A dry run was used to choose the size: about 900 cases, which
leaves room for three wrong ones. It printed no verdicts. The model's own check for personal
questions is switched off, so only the rules and the gate stand guard. The questions come from the
same bank as before.

**Closing the hole for typos: what counts as passing (step 14).** The hole was wider than "m". The
gate's list of known words came from the router, which learned the "m" of "8 p.m." and typos such as
"ym" and "acount". So the gate now has a stricter list of its own. It also refuses the same questions
with "my" left out ("when was pan delivered"). Only tuning questions were used to write this. Two
checks decide it, and both were set down before either was run:

- 600 new mistyped questions, 400 of them personal, by a writer who hasn't seen the rules. It passes
  if the highest rate of personal ones let through, with 95% confidence, is under 2%. That allows 3.
- The bigger test again, with the same size and pass mark, on 20 new runs: seeds 1020 to 1039.

The router is unchanged, so what the model is told is too, and the recorded replies still apply.

**The typo fix passed, one of its two checks only just (step 14).** Of the 400 mistyped personal
questions, 3 got through, the most allowed. The version before let 6 through and would have failed.
Nobody has read which 3, so the set can be used again. In the bigger test none of 851 cases was
wrong. On the same runs the version before had 2 wrong, for 30 of its 2,183 reused replies. Given
up: hits fall from 10.7% to 10.4%, about $0.40 a month
([typos](../results/2026-12-24-sharing.json), [bigger test](../results/2026-12-24-proof.json)). The
older results are kept, with `before-typo-fix` in their names.

**It passed, with a known hole (step 13).** 2 of 903 cases were wrong, so the rate is under 0.7%.
By plain count, 10 of 2,229 reused replies were wrong and no details leaked
([results](../results/2026-12-24-proof-before-typo-fix.json)). Both cases are personal questions with "m" typed for
"my": the gate takes a single letter for a known word. 456 different personal questions were asked,
and these were the only 2 let in. The gate was left as it was then, because a fix needed its
own unseen questions. That is step 14.

**The report's card is written for a support lead (step 13).** It said "the true rate could be up
to 4.5%", which its first reader had to ask about. It now says how many replies didn't fit, as "1
in 220", next to the limit, "1 in 100". The headline never counts the saving from reuse, because no
test here can show that reuse is safe with real customers.

**A reply is shared only when we are sure (step 12).** The router lets through whatever its rules
don't recognize as personal. On new, realistic questions that was 28% to 38% of the personal ones,
far more than the 10% on Bitext's. A second gate now asks the opposite, and says no unless the
question asks for a rule or a method, in known words. It decides only what is saved and reused, so
what the model is told didn't change and the recorded replies still apply. Given up: half the hits,
about $11 a month. Not tried: letting the model mark each reply as shareable, which needs new paid
calls.

**The first gate did badly on sealed questions (step 12).** Two sets of questions were written by
someone who hadn't seen the rules, one for tuning and one sealed. No limit was written down first,
which it should have been. The first version let through 9 of 200, or 4.5%, and that was too many
([results](../results/2026-12-24-sharing-first-gate.json)).
Its misses were all about how something stands ("is my", "has it been"), so the gate was rebuilt
around the form of the question instead of its topic words. That set was then used for tuning, and
a new sealed one was written. The result there was 1 of 300. It was scored twice with the same
frozen gate, because the writer was still polishing the general questions the first time. It gave 1
of 300 both times, and nobody has read the questions.

| Personal questions let through | Rules alone | With the gate |
|---|---|---|
| Tuning | 32 of 100 | 0 |
| First sealed set, used for tuning afterwards | 75 of 200 | 9, then 0 |
| **Second sealed set** | 85 of 300 | **1** |
| The router's own test set | 28 of 70 | 3 |

**The report now says "not proven" (step 12).** With no wrong replies left, it first showed three
green ticks and "nothing to do". But 0 of 107 only shows the rate is under 4.5%, not under 1%. So a
check can now also be "good so far, not proven", and the headline leaves out the saving from reuse.

**Shadow mode looks things up after the reply, not before (step 15).** So a slow or broken cache
can't touch the customer. Given up: a perfect copy of live timing. Two people who ask the same thing
within half a second count as reuse here, and wouldn't be.

**A reply that would be reused is not replaced (step 15).** Saving the fresh one would restart its
day, and shadow mode would then promise more reuse than there is. A test runs the same questions
live and in shadow and expects the same reuses, from the same saved replies.

**The record goes with the first call when it is plainly needed (step 16).** Most of the slowest
replies are personal questions the router missed, which are asked twice. The rule joins two checks the
gate already had: the customer's own thing is in the question, and it asks how something stands. It
takes p95 from 1.13 s to 1.03 s and about 60 cents off the monthly bill. It was picked after seeing
the recorded run, then scored on the sealed sets by totals only: 45 of 85 missed personal questions,
and 18 of 173 general ones by mistake. Given up: a plain reply for those.

**Starting both calls together was turned down (step 16).** It keeps every reply and brings p95 to
0.84 s. But 119 of 161 early calls in 1,000 questions weren't needed, which adds $12 a month, and the
bill must not go up. The figures are kept in `results/2026-12-25-speed-two-calls.json`; the code is
gone. Would change if 0.2 seconds at the slow end were worth more than that.

**Sending the record with every unsure question was turned down too (step 16).** It should add nothing
to the bill. But some general questions recorded with a record in view got a worse reply, about the
customer's last order and not the rule.

**The figures for steps 5 to 11 in this file are from before the gate.** Their results files are
dated 2026-12-23. The README and the trade-off page use the newer ones, dated 2026-12-24.

**The recommendation holds back two of the three layers (step 11).** The plan assumed all three
would ship. The numbers say otherwise: reusing replies brings $24 of the $561 saved and all of the
wrong replies. Given up: a tidier story, and a near-instant reply for one customer in five. Would
change with a week of real questions in shadow mode, where the saved reply is looked up and logged
but not sent.

**"Before" is the full price, and the README says it flatters the result (step 11).** Gemini gives
some of the discount by itself, about 12% off at the pace of real traffic (50 questions). Against
that the explicit cache saves about 81%, not 83%. The full price stays in the table because it is
the only "before" measured on all 1,000 questions.

**The dashboard is one HTML file, not an app (step 10).** `make dashboard` replays the recorded run
and writes `docs/dashboard.html`. It opens in any browser with nothing to install, and the figures
go to `results/`. Every sentence is built from the figures in Python, so tests can feed it a bad
run and check that it says so. Given up: live updates, which need a running service we don't have.

**The dashboard fails its own check, and says so (step 10).** Four of 207 reused replies were
wrong, 1.9% against a limit of 1%. That limit covers both layers. The judged figure in step 8
covers matches by meaning only, and those made none of the four. All four are one mistyped personal
question that the router let through. The router stays as it is: fixing it for a test question
would spoil the test. The page tells the reader not to reuse replies for real customers yet, and
that the discount is safe.

**It was tried on readers who hadn't seen the project (step 10).** They were models playing a
non-technical support lead, not people. The first version put 87% next to "caching" and hid that
reusing replies brings $24 of the $561 saved. The opening now gives both amounts and says what to
do. The headline claims only the saving that passes the checks: 83% today, not 87%.

**Other traffic mixes are estimated, not recorded (step 9).** Paid replies exist only for the main
mix. The real layers count the hits in every mix. Cost and wait are borrowed, for each question,
from a recorded question of the same kind. Checked on the recorded questions, the estimate gave
20.6% hits against a real 20.7%, $87 a month against $87, and a p50 of 617 ms against 622. Its p95
came out about 5% to 8% low, so p95 is reported only for the recorded mix. Given up: measured cost
and speed for two of the three mixes. Would change with a budget of about $1 more.

**The saving barely depends on the mix, the speed does (step 9).** From fewest to most repeats the
bill goes from about $96 to $71, against about $640 without caching. That is because the prefix
cache helps on every question, repeated or not. The typical wait only drops below the no-cache one
at about 37% hits, where our own replies make up for the slower prefix cache.

**1,000 questions understate the hit rate (step 9).** They are under two hours of traffic, from an
empty cache. A full day of 13,333 gave 61%, but that is too good: the bank has 536 rare answers, so
each came round about ten times. Counting every rare question as a miss leaves 33%. That is the
figure to quote, and it still leans on a limited number of wordings for common questions.

**Every kind of change empties both layers (step 9).** A policy, one word of the prompt, one item
selling out or a model setting: no old reply was used afterwards. A reindex with the same content
kept all of them. The control ignores versions and used 132 old replies. The provider's cache is
filed under a fingerprint of the same instructions, so it is replaced as well.

**The false hit rate is under 1%, on the second way of asking (step 8).** Judges saw the store's
policies and shuffled items, and weren't told which came from the cache or that some were planted.
They judged 800 different matches, resting on 129 saved replies, and 150 matches known to be bad.
The bar, set before any judging, was at most 3 mistakes in 800.

| | First test | Second test |
|---|---|---|
| What a judge saw | one question and a reply | both questions and the reply |
| Cache mistakes in 800 | 8 (1.0%) | 1 (0.1%) |
| With 95% confidence, below | 1.8% | 0.6% |
| Known bad matches caught | 117 of 150 | 134 of 150 |

The first test missed the bar. Most of its 8 were judges disagreeing about the same saved reply:
one passed it for the question it was written for, others failed it for nearly the same words. That
measures judges, not the cache. So the second test shows one judge both questions and asks whether
the reply serves the new one worse. All 950 pairs were judged again, not only the failures, which
would have tilted the result. Both results are kept in `results/`.

The one mistake: "how could I return products if I opened them" got the reply to "would it be
possible to return items if I opened them", which says yes and doesn't say how.

What this doesn't show: the judges missed 16 of the 150 known bad matches. Ten of those replies do
answer the question, such as a total for five lamps that also gives the price of one. Six ask about
the customer's own order and got general delivery times, so the judges are weaker there.

**The judge is a larger model from another company, used through its chat tool (step 8).** The plan
was Gemini 3.8 Flash, for about $3 to $4 more. This was free, and doesn't share the answering
model's blind spots. Given up: a script that repeats the judging. The sheets, verdicts and reasons
are all in `results/judge/`, and `make judge` scores them again.

**No person has checked the judges (step 8).** The plan was 100 labels made by hand. Instead a
second, different model judged those 100 without seeing the first verdicts. The two agreed on all
100, and both missed the same 6 of the 30 known bad ones. They come from the same company, so that
shows the verdicts are steady, not that they are right. Given up: the only check that doesn't rest
on a model. `make label` still makes the page for doing it, in about 15 minutes.

**A cache repeats the model's mistakes too (step 8).** In the first test 33 of the 800 matches
passed on a reply that was already wrong for its own question. Six of 237 saved replies were judged
wrong or doubtful, and popular questions reuse them most. The worst answers "what does mailing
cost?" with the price of a return label. Better matching can't fix that. A person should read the
most reused replies, so the dashboard has to list them.

**Any change empties the whole cache (step 5).** One item selling out changes the catalogue's
fingerprint, so saved replies about store hours go too. In the replay, hits fell from 19 to 7 in the
next 100 questions and were back to 18 by the end of the run. Given up: those hits. Gained: nobody
has to work out which replies an edit affects, which is where old answers slip through. A reindex
that changes nothing keeps everything. Would change if the catalogue started changing every few
minutes; then product replies would need a version of their own.

**A saved reply lives one day, counted from when it was written (step 5).** Fingerprints cover the
changes we know about. The time limit covers the rest, such as a wrong reply nobody has noticed.
Reading a reply doesn't extend its life, or the most popular mistake would live longest. Given up:
some hits on questions asked less than once a day.

**A reply is filed under what the model was told (step 5).** If a policy changes while the model is
writing, the reply is filed under the old policy and never found again.

**If Redis is down or slow, the model answers (step 5).** A lookup gives up after 0.1 seconds and
isn't retried. Given up: the savings while it's down. Not covered: many customers asking the same
new question in the same second each pay for a reply.

**The exact layer alone misses the 1% target (step 5).** It hit 14.3% of the time and 3 of the 143
hits were wrong. All three are one personal question with a typo that both checks missed, so its
general reply ("check Account > Orders") was saved and reused. The layer matched it correctly; it
should never have been in the shared cache. Nothing private was in the reply. The rules were not
changed to catch it, because it comes from the test set. Step 7 tried to catch such questions by
meaning, and that didn't work.

**Bitext's retail questions, plus our own.** The source has to be publishable and about shopping.
[Bitext
retail](https://huggingface.co/datasets/bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset)
is both, under CDLA-Sharing-1.0; that data will keep its own licence file, and the code stays MIT.
Rejected: Customer Support on Twitter (real customers, but a non-commercial licence) and Amazon's
product questions (its licence pages disagree). Given up: real customer wording. A sample of 1,000
rows also showed three limits:

- About half contained swearing. Those are filtered out.
- No phrase repeated within its topic, so the repeat pattern will be ours, and the README says so.
- The topic label isn't an answer label: "check your return policy" and "can I return an item if I
  opened it" share one. We add our own.

**Labels name the answer, and come from rules (step 1).** A hit is right when the saved reply fully
answers the new question, so that is what a label says. Bitext questions are labelled by rules in a
file, and a question that fits no rule, or two, is dropped. Given up: 1,800 questions, and any
wording the rules didn't foresee. Would change to labelling by hand if a sample showed more than
an occasional error. Details in [DATASET.md](DATASET.md).

**A saved reply can answer a narrower question (step 1).** The full store hours do answer "is
Chicago open on Sunday?". Counting that as a false hit would punish a cache for being right, so
those cases are listed one by one, in one direction only.

**Product questions are built from the catalogue (step 1).** Code writes the question and works out
the reply, so those labels can't disagree with the data. Given up: natural variety in the wording.

**Whole topics are held out (step 1).** Returns and shipping appear only in the test set. Given up:
a threshold tuned on the topics customers ask about most.

**The harness trusts the cache with nothing (step 2).** A cache never sees the answer labels, its
speed is timed from outside, and the harness keeps its own record of which request each saved reply
came from. Given up: a cache that explains its own decisions, which would be handy for debugging.

**Broken caches before real ones (step 2).** Each fake has one planted fault, and a test fails if
the harness misses it. The careless one shows why: it had the best hit rate and the biggest saving,
and 69% of its hits were wrong. Results are in `results/`.

**A leak is counted apart from a wrong reply (step 2).** A wrong return policy is a bad answer.
Another customer's refund is a privacy incident, and the target for that is zero, not under 1%.

**Repeated hits count once as evidence (step 2).** The same two wordings matching forty times is
one fact, not forty. So the bound on the false hit rate uses distinct pairs. Given up: a tighter
number. On 1,000 questions even the perfect cache only proves "under 1.2%", which is why step 8
judges 800 hits from a longer stream.

**The long tail doesn't repeat (step 2).** Each long-tail answer is needed once before any is needed
again. Given up: some realism, since rare questions do come back over a month. The error runs in the
safe direction, towards a lower hit rate.

**Three traffic mixes, not one.** The mix decides the hit rate, and ours is an assumption: 40%
common general questions, 20% customer-specific, 40% long tail. A lower-repeat and a higher-repeat
mix show how far the result moves when that is wrong.

**Tune on one set of questions, report on another.** The sets differ in the underlying question,
not only the wording. Otherwise the threshold is graded on questions it has already seen.

**800 judged hits, up to 3 errors.** With no errors, about 300 hits are enough to say "under 1%"
with 95% confidence, but one error would then fail it. 800 allows three. The judge is itself
checked on 100 of the pairs, including known bad ones. The plan was labels made by hand; a second
model did it instead (step 8).

**Near-twins get their own score.** "Can I return this?" and "Can I return this after 60 days?" are
close in wording and need different answers. If similarity can't separate them, a code check for
numbers, negations and places is added.

**Embeddings run locally.** No key and no fee per question, and anyone can reproduce the run. Its
time is counted on misses too, because every miss pays for the lookup first. Given up: possibly a
stronger hosted model.
