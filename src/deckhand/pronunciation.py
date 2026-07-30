"""Human pronunciation audio for a headword.

Recordings come from the Free Dictionary API, which serves Wiktionary's
Creative Commons recordings — real voices, no key and no account. Coverage is
patchy, so a word without a recording is a normal outcome rather than an error:
the card template falls back to Anki's own speech synthesis.
"""

from urllib.parse import quote, urlsplit

import httpx

LOOKUP_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/{word}"

# The API serves its recordings from its own host. The audio URL arrives inside
# a third-party response, so it is checked against this list before deckhand or
# the browser fetches it — netloc must match exactly, which also rules out a
# port or userinfo dressed up to look like an allowed host.
ALLOWED_AUDIO_HOSTS = frozenset({"api.dictionaryapi.dev"})

AUDIO_EXTENSIONS = frozenset({"mp3", "ogg", "wav", "m4a"})

# Cards carry a British and an American pronunciation, because that is where
# English splits loudest: "schedule", "water" and "advertisement" are different
# words out loud depending on the accent.
#
# Recordings are named "<word>-<accent>.mp3", and only these suffixes count. An
# Australian or Canadian recording is a perfectly good recording, but it is
# neither of the two accents the card labels, and a voice filed under the wrong
# label teaches the wrong pronunciation.
ACCENT_SUFFIXES = {"uk": ("-uk.", "-gb."), "us": ("-us.",)}

# A pronunciation is a second or two of mp3. The cap stops a wrong or hostile
# response from being read into memory whole.
MAX_AUDIO_BYTES = 1024 * 1024

TIMEOUT = 8.0

# The API answers in well under a second when it answers at all, but it drops
# requests often enough to be worth one retry: a British recording silently lost
# to a hiccup leaves the card with a synthesised voice instead of a real one.
LOOKUP_ATTEMPTS = 2


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.netloc.lower() in ALLOWED_AUDIO_HOSTS
        and _extension(url) in AUDIO_EXTENSIONS
    )


def _extension(url: str) -> str:
    _, _, suffix = urlsplit(url).path.rpartition(".")
    return suffix.lower()


def _accent(url: str) -> str:
    """The accent a recording's filename declares, or "" for anything else."""
    for accent, suffixes in ACCENT_SUFFIXES.items():
        if any(suffix in url for suffix in suffixes):
            return accent
    return ""


def _candidates(entries: object) -> list[str]:
    """Pull the usable audio URLs out of a dictionary API response.

    The response is third-party JSON, so every level is treated as
    unknown-shaped rather than trusted to match the documented schema.
    """
    urls = []
    if not isinstance(entries, list):
        return urls
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        phonetics = entry.get("phonetics")
        if not isinstance(phonetics, list):
            continue
        for phonetic in phonetics:
            # Entries without a recording carry an empty "audio" string.
            if isinstance(phonetic, dict):
                url = phonetic.get("audio")
                if isinstance(url, str) and _allowed(url):
                    urls.append(url)
    return urls


async def _lookup(word: str) -> object:
    """Ask the dictionary API about ``word``, or return None if it will not say.

    Audio is a bonus on the card, so every failure here is soft: a lookup that
    breaks must not cost the learner the draft Claude just spent seconds on.
    """
    url = LOOKUP_URL.format(word=quote(word, safe=""))
    for _ in range(LOOKUP_ATTEMPTS):
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                response = await client.get(url)
                # A 404 is the API's "no such word" — a real answer, not a
                # failure, so it is never retried.
                if response.status_code == httpx.codes.NOT_FOUND:
                    return None
                response.raise_for_status()
                return response.json()
        except (httpx.HTTPError, ValueError):
            continue
    return None


async def find_audio(word: str) -> dict[str, str]:
    """Find ``word``'s recordings, as {accent: url} over ACCENT_SUFFIXES' keys.

    Either accent may be missing, and so may both. A missing British recording
    is covered by the card template's synthesis; a missing American one is
    simply left out.

    Pass the headword Claude settled on, not the learner's raw input: the
    dictionary has "replenish", not "replenished".
    """
    word = word.strip()
    if not word:
        return {}

    found: dict[str, str] = {}
    for url in _candidates(await _lookup(word)):
        accent = _accent(url)
        # A word can carry several recordings of one accent; the first wins.
        if accent and accent not in found:
            found[accent] = url
    return found


async def fetch_audio(url: str) -> tuple[str, bytes] | None:
    """Download the recording at ``url``; return (extension, bytes) or None.

    The URL is re-checked here rather than trusted: by the time a card is
    added it has been through a form field, so it is browser input again.
    Redirects are not followed, which keeps the fetch on the allowed host.
    """
    if not _allowed(url):
        return None

    try:
        async with (
            httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client,
            client.stream("GET", url) as response,
        ):
            response.raise_for_status()
            if not response.headers.get("content-type", "").startswith("audio/"):
                return None
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > MAX_AUDIO_BYTES:
                    return None
    except httpx.HTTPError:
        return None

    if not data:
        return None
    return _extension(url), bytes(data)
