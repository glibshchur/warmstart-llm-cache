"""Shadow mode: what would have been reused is written down, and no customer ever gets it."""

import json
import threading
import time

import pytest

from warmstart.client import Settings
from warmstart.exact import ExactCache
from warmstart.fakes import EchoModel
from warmstart.key import versions_of
from warmstart.prompt import load_knowledge
from warmstart.replay import Hit, SavedReply, replay
from warmstart.routed import RoutedCache
from warmstart.run_shadow import score, sheet
from warmstart.semantic import Embedder, Layers, SemanticCache
from warmstart.shadow import FileLog, Shadow
from warmstart.traffic import Ask, make_traffic

NOW = versions_of(Settings(), load_knowledge())
GENERAL = Ask("How much is gift wrap?", "c01", "standard")
FRESH = SavedReply(2, "Gift wrap is $4.95.", saw_record=False, written_from=NOW)


class Holding:
    """A shared cache that always finds the same reply, and notes what it is asked to save."""

    def __init__(self, wait: float = 0, broken: bool = False):
        self.wait, self.broken, self.saved = wait, broken, []

    def lookup(self, ask):
        time.sleep(self.wait)
        if self.broken:
            raise RuntimeError("anything at all")
        old = SavedReply(1, "It costs $4.95.", saw_record=False, written_from=NOW)
        return Hit(old, "exact", "how much is gift wrap", 1.0)

    def save(self, ask, reply):
        self.saved.append(reply)


def watch(shared, *turns, **options):
    seen = []
    shadow = Shadow(shared, seen.append, **options)
    for ask, reply in turns:
        assert shadow.lookup(ask) is None
        shadow.save(ask, reply)
    shadow.close()
    return shadow, seen


def test_the_customer_never_gets_a_saved_reply():
    shadow, seen = watch(Holding(), (GENERAL, FRESH))
    assert (shadow.answered, shadow.shareable, shadow.would_reuse) == (1, 1, 1)
    assert seen[0]["saved_reply"] == "It costs $4.95."
    assert seen[0]["fresh_reply"] == FRESH.text
    assert seen[0]["written_for"] == "how much is gift wrap"


def test_a_reply_that_would_be_reused_is_not_replaced():
    """A live cache would send the old one and save nothing. Saving the fresh one here would
    restart its day, and shadow mode would then promise more reuse than there is."""
    shared = Holding()
    watch(shared, (GENERAL, FRESH))
    assert shared.saved == []


def test_a_slow_cache_costs_the_customer_nothing():
    shadow = Shadow(Holding(wait=0.3), lambda entry: None)
    started = time.perf_counter()
    shadow.lookup(GENERAL)
    shadow.save(GENERAL, FRESH)
    assert time.perf_counter() - started < 0.1
    shadow.close()
    assert shadow.would_reuse == 1


def test_a_broken_cache_or_log_is_counted_and_never_raised():
    assert watch(Holding(broken=True), (GENERAL, FRESH))[0].failures == 1

    def full_disk(entry):
        raise OSError("no space left")

    shadow = Shadow(Holding(), full_disk)
    shadow.save(GENERAL, FRESH)
    shadow.close()
    assert shadow.failures == 1
    shadow.save(GENERAL, FRESH)  # after closing: still nobody's problem
    assert shadow.skipped == 1


def test_when_it_falls_behind_it_skips_and_says_so():
    go = threading.Event()

    class Stuck(Holding):
        def lookup(self, ask):
            go.wait(5)
            return super().lookup(ask)

    shadow = Shadow(Stuck(), lambda entry: None, room=2)
    for _ in range(5):
        shadow.save(GENERAL, FRESH)
    go.set()
    shadow.close()
    assert (shadow.answered, shadow.skipped) == (2, 3)


@pytest.mark.parametrize(
    "text",
    ["Where is my order?", "Is LM-20001 on its way?", "I'm Owen, owen@example.com, any news?"],
)
def test_a_question_we_would_not_share_leaves_no_words_behind(text):
    shadow, seen = watch(Holding(), (Ask(text, "c01", "standard"), FRESH))
    assert (shadow.answered, shadow.shareable, seen) == (1, 0, [])


def test_a_reply_written_from_a_record_is_flagged_and_not_written_down():
    secret = SavedReply(2, "Owen, your order is late.", saw_record=True, written_from=NOW)
    shadow, seen = watch(Holding(), (GENERAL, secret))
    assert shadow.needed_record == 1
    assert seen[0]["needed_record"] is True
    assert "Owen" not in json.dumps(seen)
    assert "c01" not in json.dumps(seen)


def test_only_you_can_read_the_log(tmp_path):
    path = tmp_path / "new" / "log.jsonl"
    log = FileLog(path)
    log({"asked": "é"})
    log({"asked": "b"})
    assert [json.loads(line)["asked"] for line in path.read_text().splitlines()] == ["é", "b"]
    assert path.stat().st_mode & 0o077 == 0


def test_it_predicts_exactly_what_the_live_cache_reuses(redis, namespace):
    """The point of shadow mode. The same questions, once live and once in shadow."""
    embed, stream = Embedder(), make_traffic(400)

    def layers(part):
        name = f"{namespace}:{part}"
        first = ExactCache(redis, lambda: NOW, namespace=name)
        return Layers(first, SemanticCache(redis, lambda: NOW, embed, namespace=name))

    live = replay(stream, RoutedCache(layers("live")), EchoModel())
    seen = []
    shadow = Shadow(layers("shadow"), seen.append, room=len(stream))
    rows = replay(stream, shadow, EchoModel())
    shadow.close()
    for part in ("live", "shadow"):
        redis.ft(f"{namespace}:{part}:semantic").dropindex()

    assert all(row.verdict == "miss" for row in rows)
    expected = {n: (r.saved_from, r.layer) for n, r in enumerate(live) if r.layer}
    assert {e["id"]: (e["saved_id"], e["layer"]) for e in seen} == expected
    assert {layer for _, layer in expected.values()} == {"exact", "semantic"}
    assert all(e["written_for"] == stream[e["saved_id"]].ask.text for e in seen)
    assert (shadow.failures, shadow.skipped) == (0, 0)


def entry(asked, written_for="b", needed_record=False):
    return {
        "asked": asked,
        "written_for": written_for,
        "tier": "plus",
        "layer": "exact",
        "saved_reply": "s",
        "fresh_reply": "f",
        "needed_record": needed_record,
    }


def test_the_sheet_holds_each_case_once():
    found = sheet([entry("a"), entry("a"), entry("c")], most=10)
    assert sorted(line["asked"] for line in found) == ["a", "c"]
    assert {line["verdict"] for line in found} == {""}
    assert len(sheet([entry(str(n)) for n in range(50)], most=10)) == 10


def judged(right, wrong=0, blank=0):
    verdicts = ["right"] * right + ["wrong"] * wrong + [""] * blank
    return [entry(str(n)) | {"verdict": v} for n, v in enumerate(verdicts)]


@pytest.mark.parametrize(
    "lines, ready",
    [
        (judged(800), True),
        (judged(797, wrong=3), True),
        (judged(796, wrong=4), False),
        (judged(100), False),  # no mistakes, and still far too few to know
        (judged(800, blank=1), False),  # an unread case may be the wrong one
        (judged(799) + [entry("x", needed_record=True) | {"verdict": "right"}], False),
    ],
)
def test_reuse_is_only_switched_on_with_enough_proof(lines, ready):
    assert score(lines)["ready"] is ready


def test_a_misspelled_verdict_is_not_guessed_at():
    with pytest.raises(ValueError, match="rihgt"):
        score([entry("a") | {"verdict": "rihgt"}])
