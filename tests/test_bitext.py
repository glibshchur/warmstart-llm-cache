from warmstart.bitext import TypoFixer, label

RULES = [
    {"answer": "opened", "if": "opened"},
    {"answer": "policy", "if": "return polic", "unless": "process"},
]


def test_a_question_needs_exactly_one_matching_rule():
    assert label("can i return it if i opened it", RULES) == "opened"
    assert label("is this about something else", RULES) is None
    # Two rules match, so the label would be a guess.
    assert label("return policy for opened items", RULES) is None
    assert label("return policy and process", RULES) is None


def test_typos_are_fixed_for_matching_only_towards_known_words():
    fix = TypoFixer(["check the return policy"] * 3)
    assert fix("chekc teh retrun polcy?") == "check teh return policy"
    assert fix("kettle") == "kettle"
