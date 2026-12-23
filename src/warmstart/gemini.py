"""The Gemini adapter: the only file that imports Google's SDK."""

from __future__ import annotations

import os
import time
from uuid import uuid4

from google import genai
from google.genai import errors, types

from warmstart.client import (
    Finish,
    ModelReply,
    ModelRequest,
    PrefixCache,
    Settings,
    price_for,
)
from warmstart.prefix import PrefixStore

FINISH = {
    "STOP": Finish.STOP,
    "MAX_TOKENS": Finish.MAX_TOKENS,
    "SAFETY": Finish.BLOCKED,
    "PROHIBITED_CONTENT": Finish.BLOCKED,
    "BLOCKLIST": Finish.BLOCKED,
    "SPII": Finish.BLOCKED,
}
TRIES = 4
BUSY = {429, 500, 502, 503, 504}
GONE = {403, 404}  # how Gemini answers when a named cache doesn't exist


class GeminiClient:
    """``prefix_cache`` says how to use Gemini's own cache.

    ``False`` is for the no-cache baseline. Gemini reuses the start of recent prompts by itself
    and has no switch to stop it. A random marker at the very front makes every prompt start
    differently, so nothing can be reused. ``"automatic"`` sends the prompt as it is and takes what
    comes. ``"explicit"`` names a cache we created (see ``prefix.py``).
    """

    def __init__(self, settings: Settings, *, prefix_cache: PrefixCache):
        price_for(settings.model)
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set: copy .env.example to .env and fill it")
        self.settings = settings
        self.prefix_cache = prefix_cache
        self._client = genai.Client(
            api_key=key,
            http_options=types.HttpOptions(
                # The stable version has no explicit caches: creating one is a 404 with no message.
                api_version="v1beta",
                timeout=60_000,
                # The SDK's own retries would hide their waiting time inside our latency.
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        self.prefixes = PrefixStore(self._client, settings.model)

    def count_tokens(self, text: str) -> int:
        """Free: counting is not billed."""
        found = self._client.models.count_tokens(model=self.settings.model, contents=text)
        return found.total_tokens or 0

    def generate(self, request: ModelRequest) -> ModelReply:
        config = types.GenerateContentConfig(
            temperature=self.settings.temperature,
            max_output_tokens=self.settings.max_output_tokens,
            thinking_config=types.ThinkingConfig(thinking_level=self.settings.thinking.upper()),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        marker = "" if self.prefix_cache else f"[{uuid4().hex}]\n\n"
        explicit, lost_ms = self.prefix_cache == "explicit", 0.0
        for attempt in range(1, TRIES + 1):
            # Only the call that worked is timed. Being told to slow down is caused by our own
            # test load, not by anything a customer would wait for.
            started = time.perf_counter()
            # Gemini takes the instructions or the name of a cache that holds them, never both.
            name = self.prefixes.name_for(request.system) if explicit else None
            config.cached_content = name
            config.system_instruction = None if name else marker + request.system
            try:
                found = self._client.models.generate_content(
                    model=self.settings.model, contents=request.prompt, config=config
                )
            except errors.APIError as error:
                if name and error.code in GONE and attempt < TRIES:
                    # Someone deleted it, or it ran out early. Send everything this time.
                    self.prefixes.forget(name)
                    explicit = False
                    lost_ms = (time.perf_counter() - started) * 1000  # our doing, so it counts
                    continue
                if error.code not in BUSY or attempt == TRIES:
                    raise
                time.sleep(2**attempt)
                continue
            return to_reply(found, lost_ms + (time.perf_counter() - started) * 1000)
        raise AssertionError("unreachable")


def to_reply(found: types.GenerateContentResponse, ms: float) -> ModelReply:
    usage = found.usage_metadata
    if usage is None or not usage.prompt_token_count:
        raise RuntimeError("Gemini sent no token counts, so this call can't be priced")
    reason = found.candidates[0].finish_reason if found.candidates else None
    blocked = Finish.BLOCKED if not found.candidates else Finish.OTHER
    return ModelReply(
        text=(found.text or "") if found.candidates else "",
        finish=FINISH.get(getattr(reason, "value", ""), blocked),
        input_tokens=usage.prompt_token_count,
        cached_tokens=usage.cached_content_token_count or 0,
        output_tokens=(usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
        ms=ms,
    )
