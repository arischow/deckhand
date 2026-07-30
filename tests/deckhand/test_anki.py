import base64

import httpx
import pytest
import respx

from deckhand.anki import (
    CARD_CSS,
    CARD_TEMPLATES,
    PRODUCTION_BACK,
    PRODUCTION_FRONT,
    RECOGNITION_BACK,
    RECOGNITION_FRONT,
    AnkiClient,
    AnkiError,
    AnkiUnavailableError,
    media_filename,
)
from deckhand.models import FIELD_NAMES, Card

URL = "http://127.0.0.1:8765"


@pytest.fixture
def client():
    return AnkiClient(base_url=URL, deck="Deckhand", model_name="Deckhand English")


@pytest.fixture
def card():
    return Card(word="replenish", pos="verb", definition="to fill up again")


def ok(result):
    return httpx.Response(200, json={"result": result, "error": None})


async def test_invoke_raises_on_error_field_despite_http_200(client):
    with respx.mock:
        respx.post(URL).mock(
            return_value=httpx.Response(200, json={"result": None, "error": "deck was not found"})
        )

        with pytest.raises(AnkiError, match="deck was not found"):
            await client.version()


async def test_connection_refused_becomes_a_readable_message(client):
    with respx.mock:
        respx.post(URL).mock(side_effect=httpx.ConnectError("refused"))

        with pytest.raises(AnkiUnavailableError, match="Start Anki"):
            await client.version()


async def test_is_available_is_false_when_anki_is_down(client):
    with respx.mock:
        respx.post(URL).mock(side_effect=httpx.ConnectError("refused"))

        assert await client.is_available() is False


async def test_ensure_schema_creates_the_note_type_when_missing(client):
    with respx.mock:
        route = respx.post(URL).mock(side_effect=[ok(1), ok(["Basic"]), ok(None)])

        await client.ensure_schema()

        actions = [call.request.read() for call in route.calls]
        assert b'"createDeck"' in actions[0]
        assert b'"modelNames"' in actions[1]
        assert b'"createModel"' in actions[2]
        assert b'"Recognition"' in actions[2]
        assert b'"Production"' in actions[2]


async def test_ensure_schema_leaves_a_complete_model_alone(client):
    # createModel raises "Model name already exists" on a repeat call, so the
    # existence check has to short-circuit into the migration checks — and a
    # fully current model must come out of those untouched.
    stock_templates = {t["Name"]: {"Front": t["Front"], "Back": t["Back"]} for t in CARD_TEMPLATES}
    with respx.mock:
        route = respx.post(URL).mock(
            side_effect=[
                ok(1),  # createDeck
                ok(["Basic", "Deckhand English"]),  # modelNames
                ok(list(FIELD_NAMES)),  # modelFieldNames
                ok(stock_templates),  # modelTemplates
                ok({"css": CARD_CSS}),  # modelStyling
            ]
        )

        await client.ensure_schema()

        assert route.call_count == 5
        for call in route.calls:
            body = call.request.read()
            for action in (b"createModel", b"modelFieldAdd", b"modelTemplateAdd", b"update"):
                assert action not in body


async def test_ensure_schema_upgrades_an_older_note_type_in_place(client):
    # A note type from the first release has six fields, one card template,
    # and the original css. One pass must add the fields that came later (or
    # addNote carrying a value for one of them fails), re-render the template
    # it has, add the Production card, and reset the styling to stock.
    old_fields = ["Word", "POS", "IPA", "Definition", "Example1", "Example2"]
    later_fields = [name for name in FIELD_NAMES if name not in old_fields]
    old_recognition = {"Front": "<b>{{Word}}</b>", "Back": "{{Definition}}"}
    with respx.mock:
        route = respx.post(URL).mock(
            side_effect=[
                ok(1),  # createDeck
                ok(["Deckhand English"]),  # modelNames
                ok(old_fields),  # modelFieldNames
                *[ok(None) for _ in later_fields],  # modelFieldAdd
                ok({"Recognition": old_recognition}),  # modelTemplates
                ok(None),  # updateModelTemplates
                ok(None),  # modelTemplateAdd
                ok({"css": ".card { color: pink; }"}),  # modelStyling
                ok(None),  # updateModelStyling
            ]
        )

        await client.ensure_schema()

        calls = [httpx.Response(200, content=c.request.read()).json() for c in route.calls]

        # Fields are added before the templates that reference them.
        assert [call["action"] for call in calls] == [
            "createDeck",
            "modelNames",
            "modelFieldNames",
            *["modelFieldAdd"] * len(later_fields),
            "modelTemplates",
            "updateModelTemplates",
            "modelTemplateAdd",
            "modelStyling",
            "updateModelStyling",
        ]
        by_action = {call["action"]: call for call in calls}

        field_adds = [call for call in calls if call["action"] == "modelFieldAdd"]
        # Appended in FIELD_NAMES order, past the end of what the model has, so
        # an upgraded note type ends up laid out like a freshly created one.
        assert [call["params"]["fieldName"] for call in field_adds] == later_fields
        assert [call["params"]["index"] for call in field_adds] == [
            len(old_fields) + offset for offset in range(len(later_fields))
        ]

        rerendered = by_action["updateModelTemplates"]["params"]["model"]["templates"]
        # Only templates the model already has are re-rendered here; the
        # Production card must be added, not updated into existence.
        assert list(rerendered) == ["Recognition"]
        assert "{{Source}}" in rerendered["Recognition"]["Back"]
        assert "{{AudioUK}}" in rerendered["Recognition"]["Back"]

        added = by_action["modelTemplateAdd"]["params"]["template"]
        assert added["Name"] == "Production"

        assert by_action["updateModelStyling"]["params"]["model"]["css"] == CARD_CSS


async def test_add_note_payload_shape(client, card):
    with respx.mock:
        route = respx.post(URL).mock(return_value=ok(1234567890))

        note_id = await client.add_note(card)

        assert note_id == 1234567890
        body = route.calls[0].request.read()
        payload = httpx.Response(200, content=body).json()
        assert payload["action"] == "addNote"
        assert payload["version"] == 6
        note = payload["params"]["note"]
        assert note["deckName"] == "Deckhand"
        assert note["modelName"] == "Deckhand English"
        assert note["fields"]["Word"] == "replenish"
        assert note["tags"] == ["deckhand"]


@pytest.mark.parametrize("template", [RECOGNITION_FRONT, PRODUCTION_FRONT])
def test_no_card_front_plays_the_word(template):
    # Playing the word on the production front would speak the answer the card
    # is asking the learner to produce.
    for marker in ("{{AudioUK}}", "{{AudioUS}}", "{{tts"):
        assert marker not in template


@pytest.mark.parametrize("template", [RECOGNITION_BACK, PRODUCTION_BACK])
def test_every_answer_side_speaks_british_and_offers_american(template):
    # British is guaranteed: a real recording when there is one, Anki's own
    # voice when there is not, so the audio never contradicts the British IPA
    # printed beside it.
    assert "{{#AudioUK}}" in template
    assert "{{^AudioUK}}" in template
    assert "{{tts en_GB:Word}}" in template
    # American is a bonus, so it is shown only when a recording exists.
    assert "{{#AudioUS}}" in template
    assert "{{^AudioUS}}" not in template
    assert "en_US" not in template


@pytest.mark.parametrize(
    ("word", "accent", "expected"),
    [
        ("replenish", "uk", "deckhand-replenish-uk.mp3"),
        ("replenish", "us", "deckhand-replenish-us.mp3"),
        ("Faux Pas", "uk", "deckhand-faux-pas-uk.mp3"),
        ("a/../../etc/passwd", "uk", "deckhand-a-etc-passwd-uk.mp3"),
        ("bon appétit", "uk", "deckhand-bon-app-tit-uk.mp3"),
        ("...", "uk", "deckhand-word-uk.mp3"),
    ],
)
def test_media_filename_is_reduced_to_safe_characters(word, accent, expected):
    # Anki's media folder is a shared flat directory, and the name is
    # interpolated into a [sound:] tag, so nothing exotic survives.
    assert media_filename(word, accent, expected.rsplit(".", 1)[1]) == expected


async def test_store_audio_uploads_the_recording_and_returns_the_field_value(client):
    with respx.mock:
        route = respx.post(URL).mock(return_value=ok("deckhand-replenish-uk.mp3"))

        field = await client.store_audio("replenish", "uk", "mp3", b"ID3 audio")

        assert field == "[sound:deckhand-replenish-uk.mp3]"
        payload = httpx.Response(200, content=route.calls[0].request.read()).json()
        assert payload["action"] == "storeMediaFile"
        assert payload["params"]["filename"] == "deckhand-replenish-uk.mp3"
        assert base64.b64decode(payload["params"]["data"]) == b"ID3 audio"


async def test_can_add_surfaces_the_duplicate_reason(client, card):
    with respx.mock:
        respx.post(URL).mock(
            return_value=ok(
                [{"canAdd": False, "error": "cannot create note because it is a duplicate"}]
            )
        )

        can_add, reason = await client.can_add(card)

        assert can_add is False
        assert "duplicate" in reason


@pytest.mark.parametrize("word", ["re*plenish", "a_b", 'say "hi"', "back\\slash", "a:b"])
async def test_find_notes_escapes_search_metacharacters(client, word):
    with respx.mock:
        route = respx.post(URL).mock(return_value=ok([]))

        await client.find_notes(word)

        query = httpx.Response(200, content=route.calls[0].request.read()).json()["params"]["query"]
        for char in ("*", "_", '"', "\\", ":"):
            if char in word:
                assert "\\" + char in query
