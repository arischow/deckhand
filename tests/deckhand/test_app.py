import dataclasses
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from deckhand.config import CLAUDE_MODELS
from deckhand.models import Card
from deckhand.web import app as web

MEDIA = "https://api.dictionaryapi.dev/media/pronunciations/en"


@pytest.fixture
def drafts():
    """Make /generate return a fixed card without calling Claude or Anki."""

    async def fake_generate_card(word, model, context=""):
        return Card(word="replenish", definition="to fill up again")

    with (
        patch.object(web, "generate_card", fake_generate_card),
        patch.object(web.anki, "find_notes", side_effect=web.AnkiUnavailableError("down")),
    ):
        yield


@pytest.fixture
def adds():
    """Accept an /add, and hand back the note Anki would have received."""
    note = {}

    async def ensure_schema():
        return None

    async def can_add(card):
        return True, None

    async def add_note(card):
        note.update(card.to_anki_fields())
        return 1

    with (
        patch.object(web.anki, "ensure_schema", ensure_schema),
        patch.object(web.anki, "can_add", can_add),
        patch.object(web.anki, "add_note", add_note),
    ):
        yield note


def test_known_models_pass_through():
    for model in CLAUDE_MODELS:
        assert web.resolve_model(model) == model


def test_unknown_or_blank_model_falls_back_to_the_default():
    assert web.resolve_model("gpt-5") == web.settings.claude_model
    assert web.resolve_model("") == web.settings.claude_model


def test_default_model_is_always_offered():
    assert web.settings.claude_model in web.MODEL_CHOICES


def test_index_renders_the_model_picker():
    async def unavailable():
        return False

    with patch.object(web.anki, "is_available", unavailable):
        response = TestClient(web.app).get("/")

    assert response.status_code == 200
    for model in CLAUDE_MODELS:
        assert f'value="{model}"' in response.text
    # The configured default comes preselected.
    assert f'value="{web.settings.claude_model}" selected' in response.text


def test_generate_uses_the_selected_model():
    models = []

    async def fake_generate_card(word, model, context=""):
        models.append(model)
        raise web.GenerationError("stop here")

    with (
        patch.object(web, "generate_card", fake_generate_card),
        patch.object(web.anki, "find_notes", side_effect=web.AnkiUnavailableError("down")),
    ):
        client = TestClient(web.app)
        # Deliberately not the default, so a pass-through is distinguishable
        # from a fallback.
        client.post("/generate", data={"word": "replenish", "model": "claude-opus-5"})
        # An unknown model must not reach the generator.
        client.post("/generate", data={"word": "replenish", "model": "evil-model"})

    assert models == ["claude-opus-5", web.settings.claude_model]


async def test_generate_offers_both_recordings_for_review(drafts):
    async def fake_find_audio(word):
        return {"uk": f"{MEDIA}/replenish-uk.mp3", "us": f"{MEDIA}/replenish-us.mp3"}

    with patch.object(web, "find_audio", fake_find_audio):
        response = TestClient(web.app).post("/generate", data={"word": "replenish"})

    # Both play in the browser, and both survive the round trip to /add.
    for accent in ("uk", "us"):
        assert f'src="{MEDIA}/replenish-{accent}.mp3"' in response.text
        assert f'name="audio_{accent}" value="{MEDIA}/replenish-{accent}.mp3"' in response.text


@pytest.mark.parametrize(
    ("accents", "expected"),
    [
        (["uk", "us"], "Both recordings go into Anki"),
        (["uk"], "no American one exists"),
        (["us"], "An American recording only"),
        ([], "No recording for this word"),
    ],
)
async def test_generate_says_which_recordings_it_found(drafts, accents, expected):
    async def fake_find_audio(word):
        return {accent: f"{MEDIA}/replenish-{accent}.mp3" for accent in accents}

    with patch.object(web, "find_audio", fake_find_audio):
        response = TestClient(web.app).post("/generate", data={"word": "replenish"})

    assert expected in response.text
    # Only the accents that were found get a player and a hidden field.
    for accent in ("uk", "us"):
        assert (f'name="audio_{accent}"' in response.text) is (accent in accents)


async def test_generate_looks_the_recording_up_under_claudes_headword(drafts):
    # The learner types an inflected form; the dictionary only has the lemma.
    looked_up = []

    async def fake_find_audio(word):
        looked_up.append(word)
        return {}

    with patch.object(web, "find_audio", fake_find_audio):
        response = TestClient(web.app).post("/generate", data={"word": "replenished"})

    assert looked_up == ["replenish"]
    assert "Anki" in response.text and "own British voice" in response.text


async def test_generate_skips_the_lookup_when_audio_is_switched_off(drafts):
    called = []

    async def fake_find_audio(word):
        called.append(word)
        return {}

    with (
        patch.object(web, "settings", dataclasses.replace(web.settings, audio=False)),
        patch.object(web, "find_audio", fake_find_audio),
    ):
        TestClient(web.app).post("/generate", data={"word": "replenish"})

    assert called == []


async def test_add_puts_both_recordings_in_ankis_media_folder(adds):
    stored = []

    async def fake_fetch_audio(url):
        return "mp3", b"ID3 " + url.encode()

    async def fake_store_audio(word, accent, extension, data):
        stored.append((word, accent, extension, data))
        return f"[sound:deckhand-{word}-{accent}.{extension}]"

    with (
        patch.object(web, "fetch_audio", fake_fetch_audio),
        patch.object(web.anki, "store_audio", fake_store_audio),
    ):
        TestClient(web.app).post(
            "/add",
            data={
                "word": "replenish",
                "definition": "to fill up again",
                "audio_uk": f"{MEDIA}/replenish-uk.mp3",
                "audio_us": f"{MEDIA}/replenish-us.mp3",
            },
        )

    assert [(accent, extension) for _, accent, extension, _ in stored] == [
        ("uk", "mp3"),
        ("us", "mp3"),
    ]
    assert adds["AudioUK"] == "[sound:deckhand-replenish-uk.mp3]"
    assert adds["AudioUS"] == "[sound:deckhand-replenish-us.mp3]"


async def test_add_never_fetches_a_url_the_browser_made_up(adds):
    # audio_uk comes back through a form field, so it is browser input by the
    # time it lands here: the server must not be talked into fetching it.
    stored = []

    async def fake_store_audio(word, accent, extension, data):
        stored.append(accent)
        return "[sound:nope.mp3]"

    with patch.object(web.anki, "store_audio", fake_store_audio):
        response = TestClient(web.app).post(
            "/add",
            data={
                "word": "replenish",
                "definition": "to fill up again",
                "audio_uk": "http://169.254.169.254/latest/meta-data/",
            },
        )

    assert stored == []
    assert adds["AudioUK"] == ""
    # The card is still added; only its audio is missing.
    assert "Added" in response.text


async def test_add_survives_a_recording_that_will_not_download(adds):
    async def fake_fetch_audio(url):
        return None

    with patch.object(web, "fetch_audio", fake_fetch_audio):
        response = TestClient(web.app).post(
            "/add",
            data={
                "word": "replenish",
                "definition": "to fill up again",
                "audio_uk": f"{MEDIA}/replenish-uk.mp3",
            },
        )

    assert adds["AudioUK"] == ""
    assert "Added" in response.text
