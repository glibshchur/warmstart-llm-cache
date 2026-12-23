"""The Gemini adapter, with Google's client swapped for a stub. No key and no network."""

from types import SimpleNamespace

import pytest
from google.genai import errors, types

from warmstart import gemini
from warmstart.client import Finish, ModelRequest, Settings
from warmstart.gemini import GeminiClient, to_reply

REQUEST = ModelRequest("the system prompt", "Question: hello?")


def response(reason="STOP", cached=None, thoughts=None, text="Hi."):
    part = types.Part(text=text)
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(parts=[part], role="model"), finish_reason=reason)
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=5000,
            cached_content_token_count=cached,
            candidates_token_count=20,
            thoughts_token_count=thoughts,
        ),
    )


class StubModels:
    def __init__(self, *results):
        self.results, self.sent = list(results), []

    def generate_content(self, **sent):
        self.sent.append(sent)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)

    def build(*results, prefix_cache=False):
        client = GeminiClient(Settings(), prefix_cache=prefix_cache)
        client._client = SimpleNamespace(models=StubModels(*results))
        return client, client._client.models

    return build


def test_without_the_prefix_cache_no_two_prompts_start_the_same(make):
    client, models = make(response(), response())
    client.generate(REQUEST)
    client.generate(REQUEST)
    systems = [s["config"].system_instruction for s in models.sent]
    assert systems[0][:10] != systems[1][:10]
    assert all(s.endswith(REQUEST.system) for s in systems)


def test_with_the_prefix_cache_the_prompt_is_sent_untouched(make):
    client, models = make(response(), prefix_cache="automatic")
    client.generate(REQUEST)
    assert models.sent[0]["config"].system_instruction == REQUEST.system


def test_the_settings_are_what_is_sent(make):
    client, models = make(response())
    client.generate(REQUEST)
    config = models.sent[0]["config"]
    assert models.sent[0]["model"] == Settings().model
    assert (config.temperature, config.max_output_tokens) == (0.0, 400)
    assert config.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL


def test_usage_is_read_and_thinking_counts_as_output():
    reply = to_reply(response(cached=4096, thoughts=30), 5.0)
    assert (reply.input_tokens, reply.cached_tokens, reply.output_tokens) == (5000, 4096, 50)
    assert to_reply(response(), 5.0).cached_tokens == 0


@pytest.mark.parametrize(
    ("reason", "finish"),
    [
        ("STOP", Finish.STOP),
        ("MAX_TOKENS", Finish.MAX_TOKENS),
        ("SAFETY", Finish.BLOCKED),
        ("RECITATION", Finish.OTHER),
    ],
)
def test_an_unfinished_reply_is_never_called_complete(reason, finish):
    assert to_reply(response(reason), 5.0).finish is finish


def test_a_blocked_prompt_has_no_text():
    empty = response()
    empty.candidates = None
    reply = to_reply(empty, 5.0)
    assert (reply.text, reply.finish) == ("", Finish.BLOCKED)


def test_a_reply_without_token_counts_is_refused():
    unpriced = response()
    unpriced.usage_metadata = None
    with pytest.raises(RuntimeError, match="token counts"):
        to_reply(unpriced, 5.0)


def busy(code=429):
    return errors.APIError(code, {"error": {"message": "slow down", "status": "BUSY"}})


def test_only_the_call_that_worked_is_timed(make, monkeypatch):
    ticks = iter([0.0, 100.0, 100.5])  # the busy call starts at 0, the good one runs 100 to 100.5
    monkeypatch.setattr(gemini.time, "perf_counter", lambda: next(ticks))
    client, models = make(busy(), response())
    assert client.generate(REQUEST).ms == pytest.approx(500)
    assert len(models.sent) == 2


def test_it_gives_up_when_the_provider_stays_busy(make):
    client, models = make(*[busy() for _ in range(10)])
    with pytest.raises(errors.APIError):
        client.generate(REQUEST)
    assert len(models.sent) == gemini.TRIES


def test_a_bad_request_is_not_retried(make):
    client, models = make(busy(400))
    with pytest.raises(errors.APIError):
        client.generate(REQUEST)
    assert len(models.sent) == 1


def test_no_key_means_no_client(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        GeminiClient(Settings(), prefix_cache=False)


def test_it_uses_the_version_that_has_explicit_caches(monkeypatch):
    # The stable version answers 404 to creating one, which would silently cost the discount.
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    asked = {}

    def build(**options):
        asked.update(options)

    monkeypatch.setattr(gemini.genai, "Client", build)
    GeminiClient(Settings(), prefix_cache="explicit")
    assert asked["http_options"].api_version == "v1beta"
