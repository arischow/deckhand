# deckhand

A local web app for adding English vocabulary cards to Anki. Type a word, Claude
drafts the card, you edit it, one click sends it to Anki.

```
browser ──HTMX──> FastAPI ──┬── claude CLI     (card generation)
                            └── AnkiConnect    (note creation)
```

## Requirements

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- [Claude Code](https://claude.com/claude-code) installed and logged in — deckhand
  shells out to your local `claude` binary and inherits its authentication, so
  **no `ANTHROPIC_API_KEY` is needed**
- Anki running, with the [AnkiConnect](https://ankiweb.net/shared/info/2055492159)
  add-on enabled

## Run

```bash
uv sync
uv run deckhand
```

Then open http://127.0.0.1:8000.

On the first successful add, deckhand creates a `Deckhand` deck and a
`Deckhand English` note type. Nothing else in your collection is touched.

## Cards

Each note produces **two cards**, one per retrieval direction. Recognition
practice alone builds reading vocabulary but not the ability to come up with
the word while writing or speaking — the two skills need separate practice.

| Card | Front | Back |
|---|---|---|
| Recognition | the word | POS, IPA, definition, examples |
| Production | definition + examples with the word blanked out | the word, IPA, full examples |

The fields:

| Field | Example |
|---|---|
| `Word` | replenish |
| `POS` | verb |
| `IPA` | /rɪˈplenɪʃ/ |
| `Definition` | to fill something up again after it has been used or emptied |
| `Example1` | `Allow me to <b>replenish</b> your glass.` |
| `Example2` | `The team <b>replenished</b> its supplies before the second leg.` |

The word inside each example is wrapped in `<b></b>`. On the recognition back
that renders as a highlight; on the production front the same span becomes the
blank. An example without the marker is hidden on the production front so it
never gives the answer away.

Notes added before this template existed grow a production card automatically
on the next add, but their examples have no markers — edit them in Anki and
bold the word to get the blanks.

Notes are tagged `deckhand`, so `tag:deckhand` finds everything this tool added.

**Tip:** enable *Bury new siblings* and *Bury review siblings* in the deck
options. Otherwise both directions of the same word can land in one session,
and the second card is answered from short-term memory instead of recall.

## Configuration

All optional — see `.env.example`. Values are read from the environment.

| Variable | Default |
|---|---|
| `DECKHAND_DECK` | `Deckhand` |
| `DECKHAND_MODEL_NAME` | `Deckhand English` |
| `DECKHAND_MODEL` | `claude-opus-4-8` |
| `ANKI_CONNECT_URL` | `http://127.0.0.1:8765` |
| `PORT` | `8000` |

Generation runs on your Claude Code subscription rather than API billing. If you
start hitting rate limits, `DECKHAND_MODEL=claude-sonnet-5` is the lever — the
task is simple enough that it costs nothing in quality.

## Development

```bash
uv run pytest
```

Tests stub the Claude SDK and mock AnkiConnect over HTTP, so neither Anki nor a
network call is needed to run them.
