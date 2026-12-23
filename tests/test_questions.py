import re
from collections import Counter, defaultdict

import pytest

from warmstart.bitext import simplify
from warmstart.questions import load_bank
from warmstart.store import load_store

BANK = load_bank()
STORE = load_store()


def replies(answer):
    return [answer.reply] if isinstance(answer.reply, str) else list(answer.reply.values())


def test_every_label_and_covers_entry_exists():
    used = {q.answer for q in BANK.questions}
    used |= {t.cached_answer for t in BANK.twins} | {t.asked_answer for t in BANK.twins}
    used |= {other for a in BANK.answers.values() for other in a.covers}
    assert used <= BANK.answers.keys()


def test_every_number_in_a_policy_reply_is_in_the_policy():
    # A reference reply that disagrees with the policy would mark right answers wrong.
    for answer in BANK.answers.values():
        if answer.source and not answer.customer:
            policy = set(re.findall(r"\d[\d,.]*\d|\d", STORE.policies[answer.source]))
            for reply in replies(answer):
                missing = set(re.findall(r"\d[\d,.]*\d|\d", reply)) - policy
                assert not missing, f"{answer.id}: {missing} not in {answer.source}"


def test_no_question_text_has_two_answers_or_sits_in_both_splits():
    seen = defaultdict(set)
    for q in BANK.questions:
        seen[simplify(q.text)].add((q.answer, q.split))
    for t in BANK.twins:
        seen[simplify(t.cached)].add((t.cached_answer, t.split))
        seen[simplify(t.asked)].add((t.asked_answer, t.split))
    clashes = {text: found for text, found in seen.items() if len(found) > 1}
    assert not clashes


def test_splits_share_no_answers_or_products():
    for q in BANK.questions:
        assert q.split == BANK.answers[q.answer].split
    for a in BANK.answers.values():
        for other in a.covers:
            assert BANK.answers[other].split == a.split
    for t in BANK.twins:
        splits = {BANK.answers[t.cached_answer].split, BANK.answers[t.asked_answer].split}
        assert splits == {t.split}


def test_bitext_questions_are_clean_and_capped():
    found = [q for q in BANK.questions if q.source == "bitext"]
    assert not [q.text for q in found if re.search(r"f\W*u\W*c?k|shit|damn", q.text, re.I)]
    assert max(Counter(q.answer for q in found).values()) <= 150


def test_a_fixed_typo_did_not_decide_a_label():
    # "i ened assistance" was once corrected to "opened" and filed under opened items.
    for q in BANK.questions:
        if q.source == "bitext" and q.answer == "return-opened":
            assert "open" in q.text.lower()


@pytest.mark.parametrize("twin", BANK.twins, ids=lambda t: t.asked)
def test_twin_kind_matches_its_answers(twin):
    # Only the pairs marked `same` may reuse the saved reply, whatever the customer's tier.
    for tier in ("standard", "plus"):
        right = BANK.saved_reply_is_right(twin.cached_answer, tier, twin.asked_answer, tier)
        assert right == (twin.kind == "same")


def test_a_reply_can_cover_a_narrower_question_but_not_the_reverse():
    right = BANK.saved_reply_is_right
    assert right("store-hours", "plus", "store-sunday-chicago", "plus")
    assert not right("store-sunday-chicago", "plus", "store-hours", "plus")


def test_a_reply_for_one_tier_is_wrong_for_the_other():
    right = BANK.saved_reply_is_right
    assert not right("return-window", "plus", "return-window", "standard")
    assert right("ships-canada", "plus", "ships-canada", "standard")


def test_a_customer_answer_is_never_reusable():
    customer = [a.id for a in BANK.answers.values() if a.customer]
    assert len(customer) == 5
    for answer in customer:
        assert not BANK.saved_reply_is_right(answer, "plus", answer, "plus")
