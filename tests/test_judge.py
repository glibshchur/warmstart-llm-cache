"""The scoring of the judges, on made-up verdicts."""

import json

import pytest

from warmstart import run_judge
from warmstart.run_judge import agreement, pairs, read, read_labels, score, score_pairs


def key(*rows):
    names = ("id", "kind", "written_for", "answer")
    return [dict(zip(names, (*row, "a"), strict=True)) for row in rows]


KEY = key(
    (1, "original", "q1"),
    (2, "original", "q2"),
    (3, "hit", "q1"),
    (4, "hit", "q1"),
    (5, "hit", "q2"),
    (6, "known bad", "q1"),
    (7, "known bad", "q2"),
)
GOOD = dict.fromkeys(range(1, 8), "good")


def test_a_wrong_hit_is_blamed_on_the_cache_only_if_the_reply_was_right_before():
    found = score(GOOD | {2: "bad", 4: "bad", 5: "bad"}, KEY)
    assert found["cache mistakes"] == [4]
    assert found["model mistakes"] == [5]
    assert found["false hit rate"] == pytest.approx(1 / 3)


def test_unsure_counts_against_the_cache():
    assert score(GOOD | {3: "unsure"}, KEY)["wrong because of the cache"] == 1


def test_a_judge_who_passes_everything_is_found_out():
    found = score(GOOD, KEY)
    assert (found["known bad caught"], found["known bad"]) == (0, 2)
    assert score(GOOD | {6: "bad"}, KEY)["known bad caught"] == 1


def test_side_by_side_counts_worse_and_unsure_against_the_cache():
    found = score_pairs({3: "same", 4: "worse", 5: "unsure", 6: "worse", 7: "same"}, KEY)
    assert found["cache mistakes"] == [4, 5]
    assert (found["known bad caught"], found["known bad"]) == (1, 2)


def test_every_hit_and_known_bad_pair_is_judged_side_by_side():
    found = pairs()
    assert len({p["id"] for p in found}) == len(found) == 950
    assert {tuple(p) for p in found} == {("id", "plan", "reply", "question_a", "question_b")}


def test_agreement_only_counts_what_both_judged():
    one, other = {1: "good", 6: "bad", 3: "unsure"}, {6: "good", 3: "bad", 7: "bad"}
    found = agreement(one, other, KEY)
    assert (found["judged by both"], found["agreed"], found["differ"]) == (2, 1, [6])
    assert (found["known bad caught by the first"], found["known bad"]) == (1, 1)
    assert found["known bad caught by the other"] == 0


def test_the_judges_sheet_gives_nothing_away():
    items = read(run_judge.FOLDER / "items.jsonl")
    assert {tuple(item) for item in items} == {("id", "plan", "question", "reply")}
    assert [i["id"] for i in items] == [k["id"] for k in read(run_judge.FOLDER / "key.jsonl")]


def test_the_page_has_the_chosen_questions_and_no_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(run_judge, "PAGE", tmp_path / "x" / "label.html")
    page = run_judge.make_page().read_text()
    assert "/*ITEMS*/" not in page and "/*FACTS*/" not in page
    assert "known bad" not in page and "written_for" not in page
    chosen = json.loads((run_judge.FOLDER / "hundred.json").read_text())
    assert len(set(chosen)) == 100
    assert all(f'"id": {n},' in page for n in chosen)


def test_labels_have_to_cover_every_question():
    chosen = json.loads((run_judge.FOLDER / "hundred.json").read_text())
    line = " ".join(f"{n}{'gbu'[i % 3]}" for i, n in enumerate(chosen))
    labels = {r["id"]: r["verdict"] for r in read_labels(line)}
    assert labels[chosen[1]] == "bad" and len(labels) == 100
    with pytest.raises(ValueError, match="all the questions"):
        read_labels(line.rsplit(" ", 1)[0])
