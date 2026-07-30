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
"""

# Kept apart from CARD_CSS so migration can append it to the live styling
# instead of replacing it — the note type may carry hand edits made in Anki.
PRODUCTION_CSS = """\
.example b { color: #7a4a2b; }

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

RECOGNITION_BACK = """\
{{FrontSide}}
<hr id=answer>
<div class="pos">{{POS}}</div>
<div class="ipa">{{IPA}}</div>
<div class="definition">{{Definition}}</div>
<div class="example">{{Example1}}</div>
<div class="example">{{Example2}}</div>
"""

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
<div class="example">{{Example1}}</div>
<div class="example">{{Example2}}</div>
"""

CARD_TEMPLATES = [
    {"Name": "Recognition", "Front": RECOGNITION_FRONT, "Back": RECOGNITION_BACK},
    {"Name": "Production", "Front": PRODUCTION_FRONT, "Back": PRODUCTION_BACK},
]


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
                css=CARD_CSS + "\n" + PRODUCTION_CSS,
                cardTemplates=CARD_TEMPLATES,
            )
            return

        # A model created before a template existed lacks it; adding it in
        # place makes Anki generate the new card for every existing note.
        current = await self._invoke("modelTemplates", modelName=self.model_name)
        missing = [t for t in CARD_TEMPLATES if t["Name"] not in current]
        if not missing:
            return
        for template in missing:
            await self._invoke("modelTemplateAdd", modelName=self.model_name, template=template)

        styling = await self._invoke("modelStyling", modelName=self.model_name)
        if ".production" not in styling["css"]:
            await self._invoke(
                "updateModelStyling",
                model={"name": self.model_name, "css": styling["css"] + "\n" + PRODUCTION_CSS},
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
