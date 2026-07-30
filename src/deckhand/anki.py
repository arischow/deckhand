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
.example { color: #444; font-size: 17px; text-align: left; margin: 6px 0; }
.source { color: #999; font-size: 14px; font-style: italic; text-align: left; margin-top: 14px; }
"""

CARD_FRONT = '<div class="word">{{Word}}</div>'

CARD_BACK = """\
{{FrontSide}}
<hr id=answer>
<div class="pos">{{POS}}</div>
<div class="ipa">{{IPA}}</div>
<div class="definition">{{Definition}}</div>
<div class="example">{{Example1}}</div>
<div class="example">{{Example2}}</div>
{{#Source}}<div class="source">{{Source}}</div>{{/Source}}
"""


class AnkiError(RuntimeError):
    """AnkiConnect reached, but it refused the request."""


class AnkiUnavailableError(AnkiError):
    """Anki is not running, or AnkiConnect is not listening."""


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
        """Create the deck and note type if they are missing. Safe to repeat."""
        # createDeck is idempotent and returns the existing id if present.
        await self._invoke("createDeck", deck=self.deck)

        # createModel raises "Model name already exists" on a second call, so
        # the existence check is required rather than defensive.
        existing = await self._invoke("modelNames")
        if self.model_name in existing:
            await self._migrate_fields()
            return

        await self._invoke(
            "createModel",
            modelName=self.model_name,
            inOrderFields=list(FIELD_NAMES),
            css=CARD_CSS,
            cardTemplates=[{"Name": "Recognition", "Front": CARD_FRONT, "Back": CARD_BACK}],
        )

    async def _migrate_fields(self) -> None:
        """Bring a note type from an older deckhand up to the current field set.

        addNote fails if the payload carries a field the note type does not
        have, so fields added to FIELD_NAMES after a user's first run must be
        added to their existing note type too. Existing notes get the new
        field with an empty value.
        """
        fields = await self._invoke("modelFieldNames", modelName=self.model_name)
        missing = [name for name in FIELD_NAMES if name not in fields]
        if not missing:
            return

        for offset, name in enumerate(missing):
            await self._invoke(
                "modelFieldAdd",
                modelName=self.model_name,
                fieldName=name,
                index=len(fields) + offset,
            )
        # Deckhand owns this note type, so overwriting the template with the
        # current stock one (which renders the new fields) is safe.
        await self._invoke(
            "updateModelTemplates",
            model={
                "name": self.model_name,
                "templates": {"Recognition": {"Front": CARD_FRONT, "Back": CARD_BACK}},
            },
        )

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
