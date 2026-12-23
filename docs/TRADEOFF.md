# Which cache layers are worth having, and which aren't yet

Written 2026-12-23. Every number comes from a committed file in [`results/`](../results/), on
recorded replies from one model (`gemini-3.5-flash-lite`) and synthetic questions. The reasoning
behind each step is in [the build plan](BUILD-PLAN.md).

## The short version

| Layer | Takes off a $648 monthly bill | What it does to the wait | Risk of a wrong reply |
|---|---|---|---|
| Provider prefix cache | **$537** | adds about 0.08 s to every new reply | none added: every reply is still written fresh |
| + exact match | $17 more | a reused reply takes under 0.01 s | 4 of 144 were wrong |
| + match by meaning | $7 more | the same, and about 3 ms more for everyone else | none of 90 were wrong; judged under 0.6% |

**Turn on the prefix cache now. Hold the other two back** until personal questions are caught more
reliably, and then decide on speed, because the money left to save is about $24 a month.

(4 in 144 is with the prefix cache on. The exact layer replayed alone had 3 wrong in 143.)

## Where caching wins

**The prefix cache is nearly all of the saving.** The assistant sends the same 4,700 tokens of
policies and catalogue with every question, and the provider charges a tenth for text it already
holds. That needs no judgment about which questions are alike, and it never reuses a reply. Its
rent is about $3.50 a month, which pays for itself at around 2,600 questions.

**It barely depends on how often customers repeat themselves.** The bill came to $96 with few
repeats and $71 with many, against about $640 without caching. Our traffic pattern is an
assumption, and this is the one result that survives being wrong about it.

**A reused reply is almost instant.** For the 21% of customers who got one, 0.6 seconds became a few
milliseconds. If the reused layers are ever switched on, that is the reason.

## Where it doesn't

**It doesn't fix slow replies.** With every layer on, the typical wait went from 0.59 s to 0.62 s
and the slowest 5% from 0.97 s to 1.11 s. The prefix cache makes each new reply slower, and the
slowest replies are always new ones, so reusing a fifth of them doesn't help there. If the slow end
is what hurts, caching is the wrong tool. Shorter replies, or showing words as they are written,
would be the next things to try. Neither was tested here.

**Without the prefix cache, reuse is slightly faster and far dearer.** Exact and meaning together
bring the typical wait to 0.56 s and the bill to $517. That is $430 a month more to save about 0.07
s.

**Once a new reply is cheap, reusing one saves little.** Alone, the exact layer takes $91 off the
bill. On top of the prefix cache it takes $17.

**The exact layer is where the wrong replies came from.** Matching by meaning sounds like the risky
layer, but all four trace back to one mistyped personal question, "I need to fid my shipment, where
could I do it?". Neither the rules nor the model saw that it was about the customer's own order, so
a general reply was saved and reused word for word. Nothing private was in it. The match was
perfect; the question should never have reached the shared cache.

**Matching by meaning is only safe because it is timid.** A similarity score measures the topic.
"Which is taller, A or B?" and "which is heavier, A or B?" score 0.97 out of 1. At the threshold we
use, the score alone was right 59% of the time. So a match must also agree on every product,
number, "not" and action. That made it right 413 times in 413, and cut the hits from 23% to 8%. It
reused none of the 12 near-twin pairs that really do share an answer. It also needs word lists that
somebody has to keep up to date.

## How wrong can we afford to be?

A threshold is a business choice, not a technical one. Reusing replies saves $24 a month here. At
400,000 questions and a 21% hit rate that is about 83,000 reused replies, so a 1% error rate means
about 830 wrong replies a month, for $24. Three cents of saving for each wrong reply is a bad
trade, and it stays bad well below 1%. So the case for reuse rests on speed, and the error rate has
to be far below 1% before it is worth it.

That changes with a dearer model, longer replies or many more repeats. The sum is worth redoing with
real traffic, not carrying over from here.

## Recommendation

1. **Now: the explicit prefix cache.** Watch the share of replies that get the discount. When it
   fails, replies stay correct and only the bill changes, so nobody would notice.
2. **Next: the other two layers in shadow mode for a week,** about 93,000 questions. Look up every
   question, write down what would have been reused, and send the freshly written reply anyway. No
   customer sees a cached reply. Shadow mode isn't built yet.
3. **Then judge 800 of those would-be matches,** from both layers, with a person reading at least
   100. Switch on the exact layer if personal questions stay out and the wrong ones are far under
   1%. Add matching by meaning only if the exact layer leaves enough repeats behind to be worth its
   upkeep.

Whatever is switched on, keep the key and the two guards around it:

- The key holds the model, its settings, the customer's tier, and a fingerprint of the prompt,
  policies and catalogue. Changing one word of the prompt left no old reply in use. Without that
  check, 132 old replies went out after a policy change.
- A question that needs a customer's record never enters the shared cache. The tier in the key can't
  prevent a leak, since two customers in the same tier can both ask "where is my order?".
- Saved replies expire after a day, counted from when they were written.

## How much to trust this

- **The traffic is ours.** The questions are synthetic, and so is how often they repeat. That
  decides the hit rate: 10%, 21% or 37% across our three patterns. Cost and speed for two of the
  three are estimates.
- **"Full price" is a little unfair.** Gemini gives some of the discount by itself, and the $648
  was measured with that blocked. At the pace of real traffic it took about 12% off, on 50
  questions. Against that, the explicit cache saves about 81%, not 83%.
- **No person has checked the wrong-reply rate.** Judge models compared 800 matches by meaning and
  found one mistake. A first way of asking them found eight, which missed our bar. Most of those
  were judges disagreeing about the same reply, so all 950 pairs were judged again with both
  questions in view. Both results are in `results/`. The judges also missed 16 of 150 matches known
  to be bad.
- **The judges covered matches by meaning only.** The exact layer's four mistakes were counted with
  our own labels.
- **Speeds were recorded about 40 minutes apart.** The 0.08 s comes from a separate, side-by-side
  run of 200 questions. Read any p95 change under about 10% as noise.
- **A cache repeats the model's own mistakes.** Judges found 6 of 237 saved replies wrong or
  doubtful for the very question they were written for. No threshold fixes that; someone has to
  read the replies reused most.
