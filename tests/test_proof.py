"""The bigger test counts each case once, and can fail."""

from warmstart.replay import Row
from warmstart.run_proof import NeverAsks, passed, tally
from warmstart.store import load_store
from warmstart.traffic import Ask, Request


def run(*rows):
    """Rows of (question, verdict, saved_from)."""
    stream = [Request(Ask(q, "c01", "standard"), q, "a", "common") for q, *_ in rows]
    found = [Row(q, q, "c01", "common", v, "exact", s, 0.0, 0.0) for q, v, s in rows]
    return stream, found


def test_a_repeat_of_the_same_case_counts_once_even_in_another_run():
    one = run(("q", "miss", None), ("q", "right", 0), ("q", "right", 0), ("p", "right", 0))
    found = tally([one, one])
    assert (found["questions"], found["reused"], found["cases"]) == (8, 6, 2)


def test_every_wrong_reply_and_leak_is_found():
    found = tally(
        [run(("q", "miss", None), ("p", "wrong", 0), ("r", "leak", 0), ("p", "wrong", 0))]
    )
    assert (found["wrong"], found["leaks"], found["wrong cases"]) == (3, 1, 2)
    assert found["the wrong ones"] == [["q", "p"], ["q", "r"]]


def test_no_mistakes_only_passes_when_enough_was_checked():
    def of(n):
        return tally([run(("q", "miss", None), *((f"p{i}", "right", 0) for i in range(n)))])

    assert not passed(tally([run(("q", "miss", None))]))
    assert not passed(of(107))
    assert passed(of(300))
    assert not passed(of(300) | {"leaks": 1})


def test_the_model_never_admits_it_needs_the_record():
    who = load_store().customers[0]
    slipped = Ask("I need to fid my shipment, where could I do it?", who.id, who.tier)
    assert not NeverAsks(None).answer(slipped).saw_record
