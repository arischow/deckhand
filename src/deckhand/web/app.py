from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from deckhand.anki import AnkiClient, AnkiError, AnkiUnavailableError
from deckhand.config import CLAUDE_MODELS, load_settings
from deckhand.generator import GenerationError, generate_card
from deckhand.models import Card
from deckhand.pronunciation import fetch_audio, find_audio

HERE = Path(__file__).parent

settings = load_settings()
anki = AnkiClient(
    base_url=settings.anki_connect_url,
    deck=settings.deck,
    model_name=settings.model_name,
)

# The standard choices, plus the env-configured model if it is something else.
MODEL_CHOICES = dict(CLAUDE_MODELS)
MODEL_CHOICES.setdefault(settings.claude_model, settings.claude_model)


def resolve_model(requested: str) -> str:
    """Map the form value to an allowed model; free-form input never reaches the SDK."""
    return requested if requested in MODEL_CHOICES else settings.claude_model


app = FastAPI(title="deckhand")
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


def _error(request: Request, message: str, *, status: int = 200) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "_error.html", {"message": message}, status_code=status
    )


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "anki_ok": await anki.is_available(),
            "deck": settings.deck,
            "models": MODEL_CHOICES,
            "claude_model": settings.claude_model,
        },
    )


@app.post("/generate", response_class=HTMLResponse)
async def generate(
    request: Request,
    word: Annotated[str, Form()],
    context: Annotated[str, Form()] = "",
    force: Annotated[bool, Form()] = False,
    model: Annotated[str, Form()] = "",
) -> HTMLResponse:
    word = word.strip()
    context = context.strip()
    model = resolve_model(model)
    if not word:
        return _error(request, "Type a word first.")

    # Check for an existing card before spending a generation. If Anki is not
    # running we cannot check, but there is no reason to block drafting.
    if not force:
        try:
            if await anki.find_notes(word):
                return templates.TemplateResponse(
                    request,
                    "_duplicate.html",
                    {"word": word, "context": context, "model": model},
                )
        except AnkiUnavailableError:
            pass
        except AnkiError as exc:
            return _error(request, str(exc))

    try:
        card = await generate_card(word, model, context=context)
    except GenerationError as exc:
        return _error(request, str(exc))

    card.source = context
    # Look the recordings up under the headword Claude settled on: the learner
    # may have typed "replenished", and the dictionary only has "replenish".
    audio = await find_audio(card.word) if settings.audio else {}
    return templates.TemplateResponse(
        request, "_card_form.html", {"card": card, "model": model, "audio": audio}
    )


async def _attach_audio(card: Card, urls: dict[str, str]) -> None:
    """Move the drafted recordings into Anki's media folder and onto the card.

    Downloading is left until the card is actually added, so a draft the
    learner throws away costs nothing. A recording that fails to download
    leaves its field empty: the British side then falls back to Anki's own
    voice, and losing the American one costs the card nothing.
    """
    stored = {}
    for accent, url in urls.items():
        if not url:
            continue
        recording = await fetch_audio(url)
        if recording is not None:
            extension, data = recording
            stored[accent] = await anki.store_audio(card.word, accent, extension, data)

    card.audio_uk = stored.get("uk", "")
    card.audio_us = stored.get("us", "")


@app.post("/add", response_class=HTMLResponse)
async def add(
    request: Request,
    word: Annotated[str, Form()],
    definition: Annotated[str, Form()],
    pos: Annotated[str, Form()] = "",
    ipa: Annotated[str, Form()] = "",
    example1: Annotated[str, Form()] = "",
    example2: Annotated[str, Form()] = "",
    source: Annotated[str, Form()] = "",
    audio_uk: Annotated[str, Form()] = "",
    audio_us: Annotated[str, Form()] = "",
) -> HTMLResponse:
    try:
        card = Card(
            word=word,
            pos=pos,
            ipa=ipa,
            definition=definition,
            example1=example1,
            example2=example2,
            source=source,
        )
    except ValueError:
        return _error(request, "A word and a definition are both required.")

    try:
        await anki.ensure_schema()
        can_add, reason = await anki.can_add(card)
        if not can_add:
            return _error(request, reason or "Anki refused this note.")
        if settings.audio:
            await _attach_audio(card, {"uk": audio_uk, "us": audio_us})
        await anki.add_note(card)
    except AnkiError as exc:
        return _error(request, str(exc))

    return templates.TemplateResponse(
        request, "_result.html", {"card": card, "deck": settings.deck}
    )


def main() -> None:
    import os

    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))
