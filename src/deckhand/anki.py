import base64
import re
from typing import Any

import httpx

from deckhand.models import FIELD_NAMES, Card

ANKI_CONNECT_VERSION = 6

CARD_CSS = """\
.card {
  font-family: -apple-system, BlinkMacSystemFont, "Helvetica Neue", sans-serif;
  font-size: 20px;
  text-align: center;
  color: #1a1a1a;
  background: #fdfdfd;
}
.word { font-size: 34px; font-weight: 600; }
.pos { color: #888; font-style: italic; }
.ipa { color: #666; font-family: "Charis SIL", "Doulos SIL", serif; }
.definition { margin: 16px 0; }
.audio { margin: 4px 0 2px; }
.accent { color: #888; font-size: 12px; letter-spacing: .08em; margin-right: 6px; }
.example { color: #444; font-size: 17px; text-align: left; margin: 6px 0; }
.example b { color: #7a4a2b; }
.source { color: #999; font-size: 14px; font-style: italic; text-align: left; margin-top: 14px; }

/* The production front turns the <b>-marked word into a blank. */
.production .example b { font-size: 0; }
.production .example b::after {
  content: "____";
  font-size: 17px;
  letter-spacing: 2px;
  color: #999;
}
/* An example without the marker would spell out the answer, so hide it. */
.production .example:not(:has(b)) { display: none; }
"""

RECOGNITION_FRONT = '<div class="word">{{Word}}</div>'

# The audio lines below appear on the answer side of both cards, next to the
# IPA: a card that played the word on its own front would be answering itself.
#
# British always plays. Wiktionary has no British recording for plenty of
# words, and there the card asks Anki to speak the word instead, which keeps
# every card's pronunciation matching its British IPA. {{tts}} needs Anki
# 2.1.20+ and a system voice for en_GB; where there is none, Anki says so on
# the card and filling AudioUK in by hand is the fix.
#
# American plays only when a real recording exists — it is the useful contrast
# for words like "schedule", not something worth synthesising.
RECOGNITION_BACK = """\
{{FrontSide}}
<hr id=answer>
<div class="pos">{{POS}}</div>
<div class="ipa">{{IPA}}</div>
{{#AudioUK}}<div class="audio"><span class="accent">UK</span>{{AudioUK}}</div>{{/AudioUK}}
{{^AudioUK}}<div class="audio"><span class="accent">UK</span>{{tts en_GB:Word}}</div>{{/AudioUK}}
{{#AudioUS}}<div class="audio"><span class="accent">US</span>{{AudioUS}}</div>{{/AudioUS}}
<div class="definition">{{Definition}}</div>
<div class="example">{{Example1}}</div>
<div class="example">{{Example2}}</div>
{{#Source}}<div class="source">{{Source}}</div>{{/Source}}
"""

# Source and the audio are absent here on purpose: both give away the word
# being asked for, one in writing and one out loud.
PRODUCTION_FRONT = """\
<div class="production">
<div class="pos">{{POS}}</div>
<div class="definition">{{Definition}}</div>
<div class="example">{{Example1}}</div>
<div class="example">{{Example2}}</div>
</div>
"""

PRODUCTION_BACK = """\
<div class="pos">{{POS}}</div>
<div class="definition">{{Definition}}</div>
<hr id=answer>
<div class="word">{{Word}}</div>
<div class="ipa">{{IPA}}</div>
{{#AudioUK}}<div class="audio"><span class="accent">UK</span>{{AudioUK}}</div>{{/AudioUK}}
{{^AudioUK}}<div class="audio"><span class="accent">UK</span>{{tts en_GB:Word}}</div>{{/AudioUK}}
{{#AudioUS}}<div class="audio"><span class="accent">US</span>{{AudioUS}}</div>{{/AudioUS}}
<div class="example">{{Example1}}</div>
<div class="example">{{Example2}}</div>
{{#Source}}<div class="source">{{Source}}</div>{{/Source}}
"""

CARD_TEMPLATES = [
    {"Name": "Recognition", "Front": RECOGNITION_FRONT, "Back": RECOGNITION_BACK},
    {"Name": "Production", "Front": PRODUCTION_FRONT, "Back": PRODUCTION_BACK},
]


class AnkiError(RuntimeError):
    """AnkiConnect reached, but it refused the request."""


class AnkiUnavailableError(AnkiError):
    """Anki is not running, or AnkiConnect is not listening."""


def media_filename(word: str, accent: str, extension: str) -> str:
    """Name the media file for one of ``word``'s recordings.

    Anki's media folder is flat and shared with the rest of the collection, so
    the name is prefixed and reduced to characters that need no escaping in a
    filename or in the ``[sound:...]`` tag. It is derived from the word rather
    than made unique, so re-adding a word replaces its recordings instead of
    leaving a second copy behind.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", word.lower()).strip("-")
    return f"deckhand-{slug or 'word'}-{accent}.{extension}"


def _escape_search(value: str) -> str:
    """Escape a value for use inside an Anki search query.

    Anki treats ``*`` and ``_`` as wildcards inside field searches, so a word
    containing either would silently match the wrong notes.
    """
    for char in ("\\", '"', "*", "_", ":"):
        value = value.replace(char, "\\" + char)
    return value


class AnkiClient:
    def __init__(self, base_url: str, deck: str, model_name: str) -> None:
        self.base_url = base_url
        self.deck = deck
        self.model_name = model_name

    async def _invoke(self, action: str, **params: Any) -> Any:
        payload = {"action": action, "version": ANKI_CONNECT_VERSION, "params": params}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(self.base_url, json=payload)
                response.raise_for_status()
                body = response.json()
        except httpx.ConnectError as exc:
            raise AnkiUnavailableError(
                f"Could not reach AnkiConnect at {self.base_url}. "
                "Start Anki and make sure the AnkiConnect add-on is enabled."
            ) from exc
        except httpx.HTTPError as exc:
            raise AnkiError(f"AnkiConnect request failed: {exc}") from exc

        # AnkiConnect answers 200 OK with a populated "error" field on failure,
        # so the status code alone tells you nothing.
        if body.get("error") is not None:
            raise AnkiError(str(body["error"]))
        return body.get("result")

    async def version(self) -> int:
        return await self._invoke("version")

    async def is_available(self) -> bool:
        try:
            await self.version()
        except AnkiError:
            return False
        return True

    async def ensure_schema(self) -> None:
        """Create or update the deck and note type. Safe to repeat."""
        # createDeck is idempotent and returns the existing id if present.
        await self._invoke("createDeck", deck=self.deck)

        # createModel raises "Model name already exists" on a second call, so
        # the existence check is required rather than defensive.
        existing = await self._invoke("modelNames")
        if self.model_name not in existing:
            await self._invoke(
                "createModel",
                modelName=self.model_name,
                inOrderFields=list(FIELD_NAMES),
                css=CARD_CSS,
                cardTemplates=CARD_TEMPLATES,
            )
            return

        # A note type from an older deckhand is made to match the code in
        # place. Fields first: templates may reference the new fields.
        await self._migrate_fields()
        await self._migrate_templates()
        await self._migrate_styling()

    async def _migrate_fields(self) -> None:
        """Bring a note type from an older deckhand up to the current field set.

        addNote fails if the payload carries a field the note type does not
        have, so fields added to FIELD_NAMES after a user's first run must be
        added to their existing note type too. Existing notes get the new
        field with an empty value.
        """
        fields = await self._invoke("modelFieldNames", modelName=self.model_name)
        missing = [name for name in FIELD_NAMES if name not in fields]
        for offset, name in enumerate(missing):
            await self._invoke(
                "modelFieldAdd",
                modelName=self.model_name,
                fieldName=name,
                index=len(fields) + offset,
            )

    async def _migrate_templates(self) -> None:
        """Make the card templates match the code.

        Deckhand owns this note type, so a template that drifted from stock —
        an older release's rendering, or a hand tweak — is overwritten, and a
        missing one is added, which makes Anki generate its card for every
        existing note.
        """
        current = await self._invoke("modelTemplates", modelName=self.model_name)
        stale = {
            t["Name"]: {"Front": t["Front"], "Back": t["Back"]}
            for t in CARD_TEMPLATES
            if t["Name"] in current
            and current[t["Name"]] != {"Front": t["Front"], "Back": t["Back"]}
        }
        if stale:
            await self._invoke(
                "updateModelTemplates", model={"name": self.model_name, "templates": stale}
            )
        for template in CARD_TEMPLATES:
            if template["Name"] not in current:
                await self._invoke("modelTemplateAdd", modelName=self.model_name, template=template)

    async def _migrate_styling(self) -> None:
        """Reset drifted styling — an older release's css, or a hand tweak —
        back to stock, on the same grounds: deckhand owns this note type."""
        styling = await self._invoke("modelStyling", modelName=self.model_name)
        if styling["css"] != CARD_CSS:
            await self._invoke(
                "updateModelStyling", model={"name": self.model_name, "css": CARD_CSS}
            )

    async def store_audio(self, word: str, accent: str, extension: str, data: bytes) -> str:
        """Put a recording in Anki's media folder; return the field value for it.

        storeMediaFile replaces a file of the same name, so this is safe to
        repeat for a word whose card is being redrafted.
        """
        filename = media_filename(word, accent, extension)
        await self._invoke(
            "storeMediaFile", filename=filename, data=base64.b64encode(data).decode()
        )
        return f"[sound:{filename}]"

    async def find_notes(self, word: str) -> list[int]:
        query = f'"note:{_escape_search(self.model_name)}" "Word:{_escape_search(word)}"'
        return await self._invoke("findNotes", query=query)

    def _note_payload(self, card: Card) -> dict[str, Any]:
        return {
            "deckName": self.deck,
            "modelName": self.model_name,
            "fields": card.to_anki_fields(),
            "tags": ["deckhand"],
        }

    async def can_add(self, card: Card) -> tuple[bool, str | None]:
        results = await self._invoke("canAddNotesWithErrorDetail", notes=[self._note_payload(card)])
        result = results[0]
        return bool(result.get("canAdd")), result.get("error")

    async def add_note(self, card: Card) -> int:
        return await self._invoke("addNote", note=self._note_payload(card))
