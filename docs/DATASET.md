# The data

Everything here is made up or synthetic. No real customer wrote any of it.

## The store

Larkmere Home is an invented homeware shop: 8 policy files, 40 products and 12 customers, in
`data/store/`. The policies use exact numbers, and the products come in lookalike families
(Finch kettle, Finch mini kettle), because those are what a similarity score mixes up.

Some replies depend on the customer's tier: a Plus member has 60 days to return an item, everyone
else has 30. Several customers share a tier, so two people can ask the same question in the same
words and need different answers.

## The questions

| Source | Questions | Where the label comes from |
|---|---|---|
| Bitext retail | 6,759 | Written rules in `data/bitext/rules.yaml` |
| Written for this project, about policies | 391 | Listed under the answer they need |
| Written for this project, about products | 1,993 | Worked out in code from the catalogue |

**What a label means.** Two questions share an answer only if one reply fully answers both. Some
replies also answer a narrower question: the full store hours answer "is Chicago open on Sunday?",
but not the other way round. Those one-way cases are listed under `covers` in
`data/questions/answers.yaml`.

**Why not Bitext's own labels.** They say what a question is about, not what reply it needs. "Check
your return policy" and "can I return an item if I opened it" share one.

**Tune and test.** Whole topics, and whole product categories, sit on one side. Returns and shipping
are only in test, payments and warranty only in tune. The product questions also use different
wording on each side.

**Near-twins.** 84 pairs try to fool a similarity score: 60 look alike and need different answers,
and 24 look different and need the same one. The 24 are there so a cache can't score well by
refusing everything.

## How the Bitext labels were checked

Of 44,884 rows, 22,311 contain swearing, 604 repeat another row and 1,812 fit no single rule. All of
those were dropped. At most 150 questions were kept for each answer.

In a random sample of 310 labelled questions, 1 label was wrong. That puts the error rate below
1.6% with 95% confidence. A search for unusual wording then found three more kinds of mistake. In
one, "I ened assistance" had been read as "opened". All four kinds were fixed and the file was
rebuilt.

## Limits

- **The labels may still be wrong about as often as the cache is allowed to be.** The target is a
  false hit rate under 1%, and the sample can't rule out label errors at that level. So the final
  rate comes from judge models that never saw these labels. No person has checked the verdicts.
- **Bitext questions sound alike.** Many are one request with different padding ("can you help me",
  "where do I do it"), so they are easier to match than real customer messages.
- **How often a question repeats is an assumption.** It decides the hit rate, and nothing in the
  data says what it should be. `data/questions/traffic.yaml` states it, in three mixes: in 1,000
  questions, about 28%, 39% or 55% could at best be answered from a cache.

## Questions for the router

`data/questions/routing.jsonl` holds 280 made-up questions, half of them personal. They exist
because the Bitext ones follow templates and were labelled by text rules, so a router made of text
rules would look better on them than it is. They were written from the store's policies and
customer records, without sight of the router. They are hard on purpose, so the miss rate on them
is not the rate to expect from real traffic. Half are for tuning and half for scoring only.

## Questions for the sharing gate

`data/questions/sharing.jsonl` holds 1,100 made-up chat messages, 600 of them personal, with the
typos, fragments and hints real chat has. They were written from the store's files only, without
sight of the code. 200 are for tuning, 400 were a sealed set that the first version of the gate did
badly on, and 500 are the second sealed set. Seven of those 500 also turn up in the other two, all
of them general or caught, and `make sharing` scores the set without them as well. The labels are
the writers' own, and no person has checked them.

`data/questions/typos.jsonl` holds 600 more, 400 of them personal, and every one has at least one
slip. In about 40% of the personal ones the slip is on or around the word that shows it is theirs,
such as "my", or that word is missing. They were written the same way, without sight of the code,
and are for scoring only. The labels are the writer's own, and no person has checked them.
