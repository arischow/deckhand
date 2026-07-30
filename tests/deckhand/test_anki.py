import httpx
import pytest
import respx

from deckhand.anki import CARD_CSS, CARD_TEMPLATES, AnkiClient, AnkiError, AnkiUnavailableError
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
    # and the original css. One pass must add the Source field (or addNote
    # carrying a Source value fails), re-render the template it has, add the
    # Production card, and reset the styling to stock.
    old_fields = ["Word", "POS", "IPA", "Definition", "Example1", "Example2"]
    old_recognition = {"Front": "<b>{{Word}}</b>", "Back": "{{Definition}}"}
    with respx.mock:
        route = respx.post(URL).mock(
            side_effect=[
                ok(1),  # createDeck
                ok(["Deckhand English"]),  # modelNames
                ok(old_fields),  # modelFieldNames
                ok(None),  # modelFieldAdd
                ok({"Recognition": old_recognition}),  # modelTemplates
                ok(None),  # updateModelTemplates
                ok(None),  # modelTemplateAdd
                ok({"css": ".card { color: pink; }"}),  # modelStyling
                ok(None),  # updateModelStyling
            ]
        )

        await client.ensure_schema()

        assert route.call_count == 9
        calls = [httpx.Response(200, content=c.request.read()).json() for c in route.calls]

        field_add = calls[3]
        assert field_add["action"] == "modelFieldAdd"
        assert field_add["params"]["fieldName"] == "Source"
        assert field_add["params"]["index"] == len(old_fields)

        templates = calls[5]
        assert templates["action"] == "updateModelTemplates"
        # Only templates the model already has are re-rendered here; the
        # Production card must be added, not updated into existence.
        assert list(templates["params"]["model"]["templates"]) == ["Recognition"]
        assert "{{Source}}" in templates["params"]["model"]["templates"]["Recognition"]["Back"]

        template_add = calls[6]
        assert template_add["action"] == "modelTemplateAdd"
        assert template_add["params"]["template"]["Name"] == "Production"

        restyle = calls[8]
        assert restyle["action"] == "updateModelStyling"
        assert restyle["params"]["model"]["css"] == CARD_CSS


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
