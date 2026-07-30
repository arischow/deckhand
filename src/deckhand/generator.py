import re
from typing import Any

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKError,
    ResultMessage,
    query,
)
from pydantic import ValidationError

from deckhand.models import Card

SYSTEM_PROMPT = """\
You write English vocabulary flashcards for an advanced learner. The cards are \
monolingual: explain the word in English, never translate it.

For the word you are given, produce:
- word: the headword, lowercase unless it is a proper noun. If the input is an \
inflected form, use the dictionary form.
- pos: the part of speech of the most common sense (verb, noun, adjective, \
adverb, phrase, ...).
- ipa: IPA transcription in British English, wrapped in forward slashes. Use \
the Gimson conventions that Oxford and Cambridge dictionaries follow: the DRESS \
vowel is /e/, never /ɛ/ — write /ˈtelɪskəʊp/, not /ˈtɛlɪskəʊp/.
- definition: one clear sentence defining the most common sense. Use plain \
language. Do not repeat the headword inside the definition.
- example1 and example2: two natural sentences using the word, in different \
contexts. Keep them under 15 words each. Wrap the word, in whatever form it \
takes in the sentence, in <b></b> tags: "She <b>replenished</b> the fridge." \
The rest of each sentence must give enough context to guess the word when it \
is blanked out.

If the word has several distinct common senses, card the most frequent one.

The learner may include the sentence or passage where they encountered the \
word, marked "Context:". When context is given:
- card the sense the context uses, even if another sense is more frequent
- make example1 the context sentence itself: trim to one sentence and fix \
typos or OCR noise, but keep the original wording — and still wrap the word \
in <b></b>
- example2 remains your own sentence, from a different setting\
"""

CARD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "word": {"type": "string", "description": "The headword in its dictionary form."},
        "pos": {"type": "string", "description": "Part of speech, e.g. verb, noun, adjective."},
        "ipa": {
            "type": "string",
            "description": "British English IPA, in slashes, Gimson style (/e/, not /ɛ/).",
        },
        "definition": {"type": "string", "description": "One-sentence English definition."},
        "example1": {
            "type": "string",
            "description": "First example sentence, the word wrapped in <b></b>.",
        },
        "example2": {
            "type": "string",
            "description": "Second example sentence, the word wrapped in <b></b>.",
        },
    },
    "required": ["word", "pos", "ipa", "definition", "example1", "example2"],
    "additionalProperties": False,
}


class GenerationError(RuntimeError):
    """Claude could not produce a usable card."""


def _mark_word(example: str, word: str) -> str:
    """Bold the headword if Claude forgot the <b></b> markers.

    The production card blanks out the <b> span, so an unmarked example would
    spell out the answer. Only an exact whole-word match is attempted; an
    inflected form stays unmarked and the card template hides that example.
    """
    if not example or "<b>" in example:
        return example
    return re.sub(rf"\b({re.escape(word)})\b", r"<b>\1</b>", example, count=1, flags=re.IGNORECASE)


def _build_options(model: str) -> ClaudeAgentOptions:
    """Configure a bare single-shot generator.

    This is one text generation, not an agent, so the whole Claude Code harness
    is stripped: no tools, no skills, and none of the user's own settings.
    """
    return ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        model=model,
        tools=[],
        allowed_tools=[],
        skills=[],
        setting_sources=[],
        permission_mode="dontAsk",
        max_turns=1,
        effort="low",
        output_format={"type": "json_schema", "schema": CARD_SCHEMA},
    )


async def generate_card(word: str, model: str, context: str = "") -> Card:
    """Draft a card for ``word``.

    ``context`` is the sentence or passage where the learner met the word; it
    steers Claude toward the sense used there and becomes example1.

    The word is passed as a prompt argument, never interpolated into a shell
    command, so input straight from the web form is safe.
    """
    word = word.strip()
    if not word:
        raise GenerationError("No word given.")

    context = context.strip()
    prompt = f"{word}\n\nContext:\n{context}" if context else word

    payload: dict[str, Any] | None = None
    try:
        async for message in query(prompt=prompt, options=_build_options(model)):
            if isinstance(message, ResultMessage):
                if message.is_error:
                    raise GenerationError(message.result or "Claude returned an error.")
                payload = message.structured_output
    except ClaudeSDKError as exc:
        raise GenerationError(
            f"Could not run Claude: {exc}. Check that the `claude` CLI is installed and logged in."
        ) from exc

    if payload is None:
        raise GenerationError("Claude returned no structured output.")

    try:
        card = Card.model_validate(payload)
    except ValidationError as exc:
        raise GenerationError(f"Claude returned an unusable card: {exc}") from exc

    return card.model_copy(
        update={
            "example1": _mark_word(card.example1, card.word),
            "example2": _mark_word(card.example2, card.word),
        }
    )
