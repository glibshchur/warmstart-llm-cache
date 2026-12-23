from warmstart.questions import RoutingQuestion
from warmstart.routed import asks_for_record
from warmstart.run_needs_record import count
from warmstart.traffic import Ask


def test_each_kind_of_mistake_is_counted_once():
    cases = [  # question, personal, what the model said without a record
        ("Where is my order?", True, "NEEDS_RECORD"),  # caught twice
        ("Where is my order?", True, "It's on its way."),  # only the router
        ("Do you sell lamps?", True, "NEEDS_RECORD"),  # only the model
        ("Do you sell lamps?", True, "Yes."),  # missed by both
        ("Do you sell lamps?", False, "Yes."),
        ("Do you sell lamps?", False, "NEEDS_RECORD"),
        ("Where is my order?", False, "Yes."),
    ]
    questions = [RoutingQuestion(text=t, personal=p, split="tune") for t, p, _ in cases]
    asks = [Ask(t, "c01", "standard") for t, *_ in cases]
    found = count(questions, asks, [reply for *_, reply in cases])
    assert found["missed by the router"] == 2
    assert found["missed by the model"] == 2
    assert found["missed by both"] == 1
    assert found["kept out by the router"] == 1
    assert found["kept out by the model"] == 1
    assert found["kept out by either"] == 2


def test_a_slightly_misspelled_code_word_still_counts():
    assert asks_for_record("NEEDS_RECORD") and asks_for_record("NEED_RECORD.")
    assert not asks_for_record("You need a record of your order number.")
