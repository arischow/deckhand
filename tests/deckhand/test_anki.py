import httpx
import pytest
import respx

from deckhand.anki import AnkiClient, AnkiError, AnkiUnavailableError
from deckhand.models import Card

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
    # existence check has to actually short-circuit.
    with respx.mock:
        templates = {"Recognition": {}, "Production": {}}
        route = respx.post(URL).mock(
            side_effect=[ok(1), ok(["Basic", "Deckhand English"]), ok(templates)]
        )

        await client.ensure_schema()

        assert route.call_count == 3
        assert b'"modelTemplates"' in route.calls[2].request.read()


async def test_ensure_schema_adds_missing_templates_to_an_older_model(client):
    # An install from before the Production template has a model with only the
    # Recognition card; the template must be added in place, not skipped.
    with respx.mock:
        route = respx.post(URL).mock(
            side_effect=[
                ok(1),
                ok(["Deckhand English"]),
                ok({"Recognition": {}}),
                ok(None),
                ok({"css": ".card { color: pink; } /* hand edit */"}),
                ok(None),
            ]
        )

        await client.ensure_schema()

        actions = [call.request.read() for call in route.calls]
        assert b'"modelTemplateAdd"' in actions[3]
        assert b'"Production"' in actions[3]
        assert b'"modelStyling"' in actions[4]
        # New rules are appended to the live styling, never replacing it, so
        # css customised by hand inside Anki survives the migration.
        styling = httpx.Response(200, content=actions[5]).json()["params"]["model"]["css"]
        assert styling.startswith(".card { color: pink; } /* hand edit */")
        assert ".production" in styling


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
