from unittest.mock import patch

from fastapi.testclient import TestClient

from deckhand.config import CLAUDE_MODELS
from deckhand.web import app as web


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
