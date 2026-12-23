import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from warmstart.client import (
    Finish,
    ModelReply,
    ModelRequest,
    Price,
    Settings,
    SpendLimit,
    SpendLimitReached,
    price_for,
)
from warmstart.env import load_env

PRICE = Price(input=1.0, cached=0.1, output=10.0)


def test_cached_tokens_are_charged_at_the_cached_price_and_not_twice():
    reply = ModelReply("", Finish.STOP, 1_000_000, 400_000, 100_000, 1.0)
    assert PRICE.usd(reply) == pytest.approx(0.6 + 0.04 + 1.0)


def test_the_most_a_call_can_cost_is_never_too_low():
    # The worst case: every byte is a token, plus a full-length reply.
    request, settings = ModelRequest("é" * 1000, "q" * 50), Settings(max_output_tokens=100)
    worst = ModelReply("", Finish.MAX_TOKENS, 2050, 0, 100, 1.0)
    assert PRICE.most(request, settings) >= PRICE.usd(worst)


def test_a_model_without_a_price_cannot_be_used():
    with pytest.raises(KeyError, match="No price"):
        price_for("gemini-unheard-of")


@pytest.mark.parametrize(
    "other",
    [
        Settings(model="gemini-3.8-flash"),
        Settings(temperature=1.0),
        Settings(thinking="low"),
        Settings(max_output_tokens=401),
    ],
)
def test_any_changed_setting_changes_the_key(other):
    request = ModelRequest("system", "prompt")
    assert request.key(Settings()) != request.key(other)


def test_changing_either_part_of_the_prompt_changes_the_key():
    prompts = [ModelRequest("a", "b"), ModelRequest("a", "c"), ModelRequest("d", "b")]
    # Moving words from one part to the other is a different prompt too.
    prompts.append(ModelRequest("ab", ""))
    assert len({p.key(Settings()) for p in prompts}) == 4


def test_the_limit_refuses_a_call_that_could_go_over():
    limit = SpendLimit(1.0, spent=0.5)
    limit.hold(0.4)
    with pytest.raises(SpendLimitReached):
        limit.hold(0.2)
    limit.settle(0.4, 0.1)  # it cost less than was held, so there's room again
    limit.hold(0.2)
    assert limit.spent == pytest.approx(0.6)


def test_calls_made_at_the_same_time_cannot_pass_the_limit_together():
    limit = SpendLimit(1.0)

    def hold(_):
        try:
            limit.hold(0.1)
            return True
        except SpendLimitReached:
            return False

    with ThreadPoolExecutor(20) as pool:
        assert sum(pool.map(hold, range(200))) in (9, 10)  # ten tenths can round just over 1


def test_env_file_fills_gaps_but_never_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("ALREADY_SET", "from the shell")
    monkeypatch.setenv("ONLY_IN_FILE", "x")
    monkeypatch.delenv("ONLY_IN_FILE")
    file = tmp_path / ".env"
    file.write_text("# comment\nALREADY_SET=from the file\nONLY_IN_FILE='yes'\n")
    load_env(file)
    assert os.environ["ALREADY_SET"] == "from the shell"
    assert os.environ["ONLY_IN_FILE"] == "yes"
