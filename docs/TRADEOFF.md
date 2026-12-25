# Which cache layers are worth having, and which aren't yet

Written 2026-12-23. Every number comes from a committed file in [`results/`](../results/), on
recorded replies from one model (`gemini-3.5-flash-lite`) and synthetic questions. The reasoning
behind each step is in [the build plan](BUILD-PLAN.md).

## The short version

| Layer | Takes off a $648 monthly bill | What it does to the wait | Wrong replies reused |
|---|---|---|---|
| Provider prefix cache | **$537** | adds about 0.08 s to every new reply | none possible: nothing is reused |
| + exact match | $7 more | a reused reply takes under 0.01 s | 0 of 60 |
| + match by meaning | $5 more | the same, and up to about 4 ms more for everyone else | 0 of 104, both layers together |

**Turn on the prefix cache now.** In a bigger test of 20,000 questions, none of 2,029 reused
replies was wrong. That passes our 1% limit, so the other two are ready for shadow mode. They should
be decided on speed: they save about $12 a month and give one customer in ten a near-instant reply.

## Where caching wins

**The prefix cache is nearly all of the saving.** The assistant sends the same 4,700 tokens of
policies and catalogue with every question, and the provider charges a tenth for text it already
holds. That needs no judgment about which questions are alike, and it never reuses a reply. Its
rent is about $3.50 a month, which pays for itself at around 2,600 questions.

**It barely depends on how often customers repeat themselves.** The bill came to $101 with few
repeats and $97 with many, against about $640 without caching. Our traffic pattern is an
assumption, and this is the one result that survives being wrong about it.

**A reused reply is almost instant.** For the 10% of customers who got one, 0.6 seconds became a
few milliseconds. If the reused layers are ever switched on, that is the reason.

## Where it doesn't

**It doesn't fix slow replies.** With every layer on, the typical wait went from 0.59 s to 0.64 s
and the slowest 5% from 0.97 s to 1.13 s. The prefix cache makes each new reply slower, and the
slowest replies are always new ones, so reusing a tenth of them doesn't help there. If the slow end
is what hurts, caching is the wrong tool. The next section says what helps.

**Shorter replies wouldn't fix it either.** An earlier version of this page suggested them. A
typical reply takes about 55 ms to write, out of roughly 650.

**Without the prefix cache, reuse is slightly faster and far dearer.** Exact and meaning together
bring the typical wait to 0.57 s and the bill to $582. That is $483 a month more to save about 0.07
s.

**Once a new reply is cheap, reusing one saves little.** Alone, the exact layer takes $38 off the
bill. On top of the prefix cache it takes $7.

**Safe reuse means less reuse.** The first version shared any reply unless a rule said the question
was personal. It reused 207 replies in 1,000 and got 4 wrong. Matching by meaning sounds like the
risky layer, but all four came from the exact one: a mistyped personal question, "I need to fid my
shipment, where could I do it?", was taken for a general one, saved, and reused word for word.

So the default was turned round. A reply is shared only if we are sure the question is general: it
asks for a rule or a way to do something, in words we know, and nothing in it asks how something
stands. That brought wrong replies to none and halved the hits, from 20.7% to 10.7%. A later
fix for typos took them to 10.4%. It also turns away plenty of general questions. On hard ones
written for the test it shared 33 of 200.

**Matching by meaning is only safe because it is timid.** A similarity score measures the topic.
"Which is taller, A or B?" and "which is heavier, A or B?" score 0.97 out of 1. At the threshold we
use, the score alone was right 59% of the time. So a match must also agree on every product,
number, "not" and action. That made it right 413 times in 413, and cut the hits from 23% to 8%. It
reused none of the 12 near-twin pairs that really do share an answer. It also needs word lists that
somebody has to keep up to date.

## What helps with slow replies

**Most slow replies are questions asked twice.** When a personal question slips past the rules, the
model asks for the customer's record and we call it again. That was 42 of the 50 slowest replies.

**One call instead of two, where the record is plainly needed.** "Help me find my package" is such a
question. Sending the record at once takes the slowest 5% from 1.13 s to 1.03 s and the bill from $99
to $98 ([results](../results/2026-12-25-speed.json)). The gain is small because it applied to only 8 of
the 46 questions that were asked twice.

**Two bigger changes were turned down.** Starting both calls together brings the slow end to 0.84 s,
but adds $12 a month, as much as reusing replies saves
([results](../results/2026-12-25-speed-two-calls.json)). Sending the record with every unsure question
should add nothing to the bill, but it can make general replies worse.

## How wrong can we afford to be?

A threshold is a business choice, not a technical one. Reusing replies saves about $12 a month
here. At 400,000 questions and a 10% hit rate that is about 42,000 reused replies, so a 1% error
rate means about 420 wrong replies a month. Three cents saved for each wrong reply is a bad trade,
and it stays bad well below 1%. That is why the gate gives up half the hits: each one is worth
$0.0003.

That changes with a dearer model, longer replies or many more repeats. The sum is worth redoing with
real traffic, not carrying over from here.

## Recommendation

1. **Now: the explicit prefix cache.** Watch the share of replies that get the discount. When it
   fails, replies stay correct and only the bill changes, so nobody would notice.
2. **Also now: send the record at once** when it is plainly needed. It adds nothing to the bill and
   takes about a tenth off the slow end. Watch the general questions it catches by mistake.
3. **Next: the other two layers in shadow mode for a week,** about 93,000 questions. Look up every
   question, write down what would have been reused, and send the freshly written reply anyway. No
   customer sees a cached reply. This is built (`make shadow`). On recorded questions it named exactly
   the replies the live cache reused. It hasn't seen a real question yet.
4. **Then judge 800 of those would-be matches,** from both layers, with a person reading at least
   100. Switch on reuse if personal questions stay out, the wrong ones are far under 1%, and a
   near-instant reply for one customer in ten is worth the upkeep of the word lists. If not, stop
   at the prefix cache: it already has 98% of the saving.

Whatever is switched on, keep the key and the two guards around it:

- The key holds the model, its settings, the customer's tier, and a fingerprint of the prompt,
  policies and catalogue. Changing one word of the prompt left no old reply in use. Without that
  check, 61 old replies went out after a policy change.
- A reply written from a customer's record never enters the shared cache, and neither does the
  reply to a question we aren't sure is general. The tier in the key can't prevent a leak, since
  two customers in the same tier can both ask "where is my order?".
- Saved replies expire after a day, counted from when they were written.

## How much to trust this

- **The traffic is ours.** The questions are synthetic, and so is how often they repeat. That
  decides the hit rate: 5%, 10% or 15% across our three patterns. Cost and speed for two of the
  three are estimates.
- **"Full price" is a little unfair.** Gemini gives some of the discount by itself, and the $648
  was measured with that blocked. At the pace of real traffic it took about 12% off, on 50
  questions. Against that, the explicit cache saves about 81%, not 83%.
- **No person has checked the wrong-reply rate.** Judge models compared 800 matches by meaning and
  found one mistake. A first way of asking them found eight, which missed our bar. Most of those
  were judges disagreeing about the same reply, so all 950 pairs were judged again with both
  questions in view. Both results are in `results/`. The judges also missed 16 of 150 matches known
  to be bad.
- **The judges covered matches by meaning only,** and before the gate was added. The gate only takes
  questions away, so it should not make matches worse, but the 800 were not judged again.
- **All reuse is under 1% wrong in our test, which isn't the same as with real customers.** Of 851
  different cases none was wrong, so the rate is under 0.4% with 95% confidence. The version before
  got 2 wrong, both typed with "m" for "my", and that was then fixed. The test draws on the same
  bank of questions as the rest, so it can't show what the fix does on typos it never met. A wrong
  reply counts as wrong by our own answer key.
- **Some typos still get through.** On 400 new mistyped personal questions, 3 did, against 6 before
  the fix. That is under 2% with 95% confidence, and it only just meets the limit we set. Letting one
  through doesn't always mean a wrong reply: someone has to ask it again, and the model has to miss
  that it needs a record.
- **The gate was tested on made-up questions.** On two sets it was not tuned on, 3 of 370 personal
  questions got through: 1 of 300 on the newest and 2 of 70 on an older one. Its first version
  let through 9 of 200 and was rebuilt.
- **Speeds were recorded about 40 minutes apart.** The 0.08 s comes from a separate, side-by-side
  run of 200 questions. Read any p95 change under about 10% as noise.
- **A cache repeats the model's own mistakes.** Judges found 6 of 237 saved replies wrong or
  doubtful for the very question they were written for. No threshold fixes that; someone has to
  read the replies reused most.
