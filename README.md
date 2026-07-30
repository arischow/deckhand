# deckhand

A local web app for adding English vocabulary cards to Anki. Type a word —
ideally with the sentence where you met it — Claude drafts the card, you edit
it, one click sends it to Anki.

Pasting the encounter sentence matters: it becomes the card's first example and
pins which sense gets carded, so the card keeps the memory hook of where you
actually met the word instead of a generic invented example.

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
| `Source` | the pasted encounter sentence, verbatim (optional) |

The word inside each example is wrapped in `<b></b>`. On the recognition back
that renders as a highlight; on the production front the same span becomes the
blank. An example without the marker is hidden on the production front so it
never gives the answer away.

With context pasted, `Example1` is the encounter sentence (cleaned up) and the
definition covers the sense it uses; `Source` keeps your original text verbatim.
The production card then asks you to recall the word from the very sentence
where you first met it — the strongest retrieval cue there is.

Note types created by an older deckhand are upgraded in place on the next add:
they gain the `Source` field, the production card, and the current styling.
Examples from before the marker convention have no `<b>`, so their production
fronts show only the part of speech and definition — edit them in Anki and bold
the word to get the blanks.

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
| `DECKHAND_MODEL` | `claude-haiku-4-5` |
| `ANKI_CONNECT_URL` | `http://127.0.0.1:8765` |
| `PORT` | `8000` |

Generation runs on your Claude Code subscription rather than API billing. The
default is the cheapest model because the task is simple enough that it costs
nothing in quality; the picker on the page can reach for Sonnet 5 or Opus 5 per
draft if a stubborn word needs it.

## Development

```bash
uv run pytest
```

Tests stub the Claude SDK and mock AnkiConnect over HTTP, so neither Anki nor a
network call is needed to run them.
