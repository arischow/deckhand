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

| Field | Example |
|---|---|
| `Word` | replenish |
| `POS` | verb |
| `IPA` | /rɪˈplenɪʃ/ |
| `Definition` | to fill something up again after it has been used or emptied |
| `Example1` | Allow me to replenish your glass. |
| `Example2` | The team replenished its supplies before the second leg. |
| `Source` | the pasted encounter sentence, verbatim (optional) |

With context pasted, `Example1` is the encounter sentence (cleaned up) and the
definition covers the sense it uses; `Source` keeps your original text verbatim.
Note types created by an older deckhand gain the `Source` field automatically on
the next add.

Notes are tagged `deckhand`, so `tag:deckhand` finds everything this tool added.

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
