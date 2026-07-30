import httpx
import pytest
import respx

from deckhand.pronunciation import MAX_AUDIO_BYTES, fetch_audio, find_audio

LOOKUP = "https://api.dictionaryapi.dev/api/v2/entries/en/replenish"
MEDIA = "https://api.dictionaryapi.dev/media/pronunciations/en"


def entries(*audio_urls: str) -> list[dict]:
    """A dictionary API response carrying the given audio URLs."""
    return [{"word": "replenish", "phonetics": [{"audio": url} for url in audio_urls]}]


def mp3(data: bytes = b"ID3 audio") -> httpx.Response:
    return httpx.Response(200, content=data, headers={"content-type": "audio/mpeg"})


async def test_both_accents_are_collected():
    with respx.mock:
        respx.get(LOOKUP).mock(
            return_value=httpx.Response(
                200,
                json=entries(
                    f"{MEDIA}/replenish-us.mp3",
                    f"{MEDIA}/replenish-uk.mp3",
                ),
            )
        )

        assert await find_audio("replenish") == {
            "us": f"{MEDIA}/replenish-us.mp3",
            "uk": f"{MEDIA}/replenish-uk.mp3",
        }


@pytest.mark.parametrize("accent", ["uk", "us"])
async def test_one_accent_is_returned_on_its_own(accent):
    # Wiktionary covers one accent and not the other for plenty of words.
    with respx.mock:
        respx.get(LOOKUP).mock(
            return_value=httpx.Response(200, json=entries(f"{MEDIA}/replenish-{accent}.mp3"))
        )

        assert await find_audio("replenish") == {accent: f"{MEDIA}/replenish-{accent}.mp3"}


async def test_the_first_recording_of_an_accent_wins():
    with respx.mock:
        respx.get(LOOKUP).mock(
            return_value=httpx.Response(
                200, json=entries(f"{MEDIA}/water-uk.mp3", f"{MEDIA}/water-uk-2.mp3")
            )
        )

        assert await find_audio("replenish") == {"uk": f"{MEDIA}/water-uk.mp3"}


@pytest.mark.parametrize("accent", ["au", "ca", "in"])
async def test_a_third_accent_is_not_passed_off_as_one_of_the_two(accent):
    # An Australian recording is a good recording, but labelling it UK or US on
    # the card would teach the wrong pronunciation. The card template speaks the
    # British side itself instead.
    with respx.mock:
        respx.get(LOOKUP).mock(
            return_value=httpx.Response(200, json=entries(f"{MEDIA}/replenish-{accent}.mp3"))
        )

        assert await find_audio("replenish") == {}


async def test_entries_without_a_recording_are_skipped():
    # Most of the API's phonetics blocks carry an empty audio string.
    with respx.mock:
        respx.get(LOOKUP).mock(return_value=httpx.Response(200, json=entries("", "")))

        assert await find_audio("replenish") == {}


async def test_unknown_word_is_not_an_error():
    with respx.mock:
        respx.get(LOOKUP).mock(
            return_value=httpx.Response(404, json={"title": "No Definitions Found"})
        )

        assert await find_audio("replenish") == {}


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(500, text="upstream is down"),
        httpx.Response(200, text="not json at all"),
    ],
)
async def test_a_broken_lookup_costs_the_draft_nothing(failure):
    with respx.mock:
        respx.get(LOOKUP).mock(return_value=failure)

        assert await find_audio("replenish") == {}


async def test_an_unreachable_api_costs_the_draft_nothing():
    with respx.mock:
        respx.get(LOOKUP).mock(side_effect=httpx.ConnectError("no route"))

        assert await find_audio("replenish") == {}


async def test_a_dropped_request_is_retried():
    # The API drops requests regularly, and a real British recording is worth
    # more than the second it costs to ask again.
    with respx.mock:
        route = respx.get(LOOKUP).mock(
            side_effect=[
                httpx.ReadTimeout("dropped"),
                httpx.Response(200, json=entries(f"{MEDIA}/replenish-uk.mp3")),
            ]
        )

        assert await find_audio("replenish") == {"uk": f"{MEDIA}/replenish-uk.mp3"}
        assert route.call_count == 2


async def test_a_word_the_api_does_not_have_is_not_asked_for_twice():
    # 404 is an answer, not a hiccup.
    with respx.mock:
        route = respx.get(LOOKUP).mock(return_value=httpx.Response(404, json={}))

        assert await find_audio("replenish") == {}
        assert route.call_count == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/replenish-uk.mp3",
        "http://api.dictionaryapi.dev/replenish-uk.mp3",  # not https
        "https://api.dictionaryapi.dev.evil.example/x.mp3",  # suffix on the host
        "https://api.dictionaryapi.dev@evil.example/x.mp3",  # host as userinfo
        "https://api.dictionaryapi.dev/replenish.exe",  # not an audio file
    ],
)
async def test_audio_url_outside_the_allowlist_is_ignored(url):
    # The URL arrives inside a third-party response, so a host or scheme the
    # code did not sanction must never reach the browser or a fetch.
    with respx.mock:
        respx.get(LOOKUP).mock(return_value=httpx.Response(200, json=entries(url)))

        assert await find_audio("replenish") == {}


@pytest.mark.parametrize(
    "payload",
    [
        {"title": "No Definitions Found"},
        [{"phonetics": "not a list"}],
        [{"phonetics": ["not a dict"]}],
        [{"phonetics": [{"audio": None}]}],
        ["not a dict"],
        [],
    ],
)
async def test_an_unexpected_response_shape_is_survivable(payload):
    with respx.mock:
        respx.get(LOOKUP).mock(return_value=httpx.Response(200, json=payload))

        assert await find_audio("replenish") == {}


async def test_the_word_is_encoded_into_the_lookup_url():
    # A multi-word or accented headword must not break the URL.
    with respx.mock:
        route = respx.get(url__startswith="https://api.dictionaryapi.dev/").mock(
            return_value=httpx.Response(404, json={})
        )

        await find_audio("faux pas")

        assert str(route.calls[0].request.url).endswith("/en/faux%20pas")


async def test_blank_word_is_not_looked_up():
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(url__startswith="https://api.dictionaryapi.dev/")

        assert await find_audio("   ") == {}
        assert not route.called


async def test_fetch_returns_the_extension_and_the_bytes():
    with respx.mock:
        respx.get(f"{MEDIA}/replenish-uk.mp3").mock(return_value=mp3())

        assert await fetch_audio(f"{MEDIA}/replenish-uk.mp3") == ("mp3", b"ID3 audio")


async def test_fetch_refuses_a_url_off_the_allowlist_without_asking_for_it():
    # By the time a card is added the URL has been through a form field, so it
    # is browser input: an attacker-supplied host would otherwise turn this
    # into a request the server makes on their behalf.
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(url__startswith="http://169.254.169.254")

        assert await fetch_audio("http://169.254.169.254/latest/meta-data/") is None
        assert not route.called


async def test_fetch_refuses_a_response_that_is_not_audio():
    with respx.mock:
        respx.get(f"{MEDIA}/replenish-uk.mp3").mock(
            return_value=httpx.Response(
                200, text="<html>gotcha</html>", headers={"content-type": "text/html"}
            )
        )

        assert await fetch_audio(f"{MEDIA}/replenish-uk.mp3") is None


async def test_fetch_refuses_an_oversized_response():
    with respx.mock:
        respx.get(f"{MEDIA}/replenish-uk.mp3").mock(return_value=mp3(b"x" * (MAX_AUDIO_BYTES + 1)))

        assert await fetch_audio(f"{MEDIA}/replenish-uk.mp3") is None


async def test_fetch_does_not_follow_a_redirect_off_the_host():
    with respx.mock:
        respx.get(f"{MEDIA}/replenish-uk.mp3").mock(
            return_value=httpx.Response(302, headers={"location": "https://evil.example/x.mp3"})
        )

        assert await fetch_audio(f"{MEDIA}/replenish-uk.mp3") is None


async def test_fetch_survives_an_empty_body():
    with respx.mock:
        respx.get(f"{MEDIA}/replenish-uk.mp3").mock(return_value=mp3(b""))

        assert await fetch_audio(f"{MEDIA}/replenish-uk.mp3") is None
