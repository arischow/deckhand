import os
from dataclasses import dataclass

# Models the UI offers, in display order. Keys are the IDs handed to the SDK.
CLAUDE_MODELS = {
    "claude-opus-5": "Opus 5",
    "claude-sonnet-5": "Sonnet 5",
    "claude-haiku-4-5": "Haiku 4.5",
}


# Values that turn DECKHAND_AUDIO off. Anything else leaves it on.
FALSEY = frozenset({"0", "false", "no", "off"})


@dataclass(frozen=True)
class Settings:
    deck: str
    model_name: str
    claude_model: str
    anki_connect_url: str
    audio: bool


def load_settings() -> Settings:
    return Settings(
        deck=os.environ.get("DECKHAND_DECK", "Deckhand"),
        model_name=os.environ.get("DECKHAND_MODEL_NAME", "Deckhand English"),
        claude_model=os.environ.get("DECKHAND_MODEL", "claude-haiku-4-5"),
        anki_connect_url=os.environ.get("ANKI_CONNECT_URL", "http://127.0.0.1:8765"),
        # Looking up a recording is the one thing deckhand sends outside your
        # machine besides the generation itself, so it can be switched off.
        audio=os.environ.get("DECKHAND_AUDIO", "1").strip().lower() not in FALSEY,
    )
