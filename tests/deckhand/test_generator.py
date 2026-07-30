from unittest.mock import patch

import pytest
from claude_agent_sdk import ClaudeSDKError, ResultMessage

from deckhand.generator import GenerationError, _build_options, generate_card

PAYLOAD = {
    "word": "replenish",
    "pos": "verb",
    "ipa": "/rɪˈplenɪʃ/",
    "definition": "to fill something up again",
    "example1": "Allow me to replenish your glass.",
    "example2": "We replenished our stocks.",
}


def result_message(**overrides):
    defaults = {
        "subtype": "success",
        "duration_ms": 1,
        "duration_api_ms": 1,
        "is_error": False,
        "num_turns": 1,
        "session_id": "test",
        "structured_output": PAYLOAD,
    }
    return ResultMessage(**(defaults | overrides))


def fake_query(*messages):
    async def _query(*, prompt, options=None, transport=None):
        for message in messages:
            yield message

    return _query


def raising_query(exc):
    async def _query(*, prompt, options=None, transport=None):
        raise exc
        yield  # pragma: no cover - makes this an async generator

    return _query


async def test_returns_a_validated_card():
    with patch("deckhand.generator.query", fake_query(result_message())):
        card = await generate_card("replenish", "claude-opus-4-8")

    assert card.word == "replenish"
    assert card.definition == "to fill something up again"


async def test_context_is_passed_through_in_the_prompt():
    prompts = []

    async def capturing_query(*, prompt, options=None, transport=None):
        prompts.append(prompt)
        yield result_message()

    with patch("deckhand.generator.query", capturing_query):
        await generate_card(
            "replenish", "claude-opus-4-8", context="  We must replenish the aquifer.  "
        )

    assert prompts == ["replenish\n\nContext:\nWe must replenish the aquifer."]


async def test_no_context_means_a_bare_word_prompt():
    prompts = []

    async def capturing_query(*, prompt, options=None, transport=None):
        prompts.append(prompt)
        yield result_message()

    with patch("deckhand.generator.query", capturing_query):
        await generate_card("replenish", "claude-opus-4-8")

    assert prompts == ["replenish"]


async def test_rejects_a_blank_word():
    with pytest.raises(GenerationError, match="No word given"):
        await generate_card("   ", "claude-opus-4-8")


async def test_error_result_is_surfaced():
    message = result_message(is_error=True, result="rate limit reached")
    with (
        patch("deckhand.generator.query", fake_query(message)),
        pytest.raises(GenerationError, match="rate limit reached"),
    ):
        await generate_card("replenish", "claude-opus-4-8")


async def test_missing_structured_output_is_an_error():
    message = result_message(structured_output=None)
    with (
        patch("deckhand.generator.query", fake_query(message)),
        pytest.raises(GenerationError, match="no structured output"),
    ):
        await generate_card("replenish", "claude-opus-4-8")


async def test_incomplete_payload_is_an_error():
    message = result_message(structured_output={"word": "replenish"})
    with (
        patch("deckhand.generator.query", fake_query(message)),
        pytest.raises(GenerationError, match="unusable card"),
    ):
        await generate_card("replenish", "claude-opus-4-8")


async def test_missing_claude_cli_is_explained():
    with (
        patch("deckhand.generator.query", raising_query(ClaudeSDKError("not found"))),
        pytest.raises(GenerationError, match="claude` CLI is installed"),
    ):
        await generate_card("replenish", "claude-opus-4-8")


def test_options_strip_the_agent_harness():
    # A stray tool or the user's own settings would make this a different
    # program than the one-shot generator it is meant to be.
    options = _build_options("claude-opus-4-8")

    assert options.tools == []
    assert options.allowed_tools == []
    assert options.skills == []
    assert options.setting_sources == []
    assert options.max_turns == 1
    assert isinstance(options.system_prompt, str)
    assert options.output_format["schema"]["additionalProperties"] is False
