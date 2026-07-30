# deckhand

A local web app for adding English vocabulary cards to Anki. Type a word —
ideally with the sentence where you met it — Claude drafts the card, you edit
it, one click sends it to Anki.

Pasting the encounter sentence matters: it becomes the card's first example and
pins which sense gets carded, so the card keeps the memory hook of where you
actually met the word instead of a generic invented example.

```
browser ──HTMX──> FastAPI ──┬── claude CLI           (card generation)
                            ├── Free Dictionary API  (pronunciation audio)
                            └── AnkiConnect          (note creation)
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
| Recognition | the word | POS, IPA, audio, definition, examples |
| Production | definition + examples with the word blanked out | the word, IPA, audio, full examples |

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
| `AudioUK` | `[sound:deckhand-replenish-uk.mp3]` (optional) |
| `AudioUS` | `[sound:deckhand-replenish-us.mp3]` (optional) |

The word inside each example is wrapped in `<b></b>`. On the recognition back
that renders as a highlight; on the production front the same span becomes the
blank. An example without the marker is hidden on the production front so it
never gives the answer away.

With context pasted, `Example1` is the encounter sentence (cleaned up) and the
definition covers the sense it uses; `Source` keeps your original text verbatim.
The production card then asks you to recall the word from the very sentence
where you first met it — the strongest retrieval cue there is.

Note types created by an older deckhand are upgraded in place on the next add:
they gain the `Source` and audio fields, the production card, and the current
styling. Examples from before the marker convention have no `<b>`, so their
production fronts show only the part of speech and definition — edit them in
Anki and bold the word to get the blanks.

Notes are tagged `deckhand`, so `tag:deckhand` finds everything this tool added.

**Tip:** enable *Bury new siblings* and *Bury review siblings* in the deck
options. Otherwise both directions of the same word can land in one session,
and the second card is answered from short-term memory instead of recall.

## Pronunciation

Every card can be heard, not just read. Deckhand looks the drafted headword up
in the [Free Dictionary API](https://dictionaryapi.dev) — no key, no account —
and offers whatever Wiktionary recordings exist for you to play in the browser
before you commit. The ones you keep are copied into Anki's media folder, so
the deck stays playable offline and syncs to your phone.

- **British always plays.** Where Wiktionary has no British recording, the card
  asks Anki to speak the word instead, so the audio never contradicts the
  British IPA printed next to it.
- **American plays when a recording exists.** It is the interesting contrast on
  *schedule*, *water* or *advertisement*, and it is never synthesised — a
  missing American recording is simply left out.
- **Other accents are skipped.** Australian and Canadian recordings are good
  recordings, but filed under a `UK` or `US` label they would teach the wrong
  pronunciation.
- **Neither front plays anything.** Speaking the word on the production front
  would answer the question it is asking, and on the recognition front the
  written word is the whole prompt.

The synthesised fallback uses Anki's `{{tts}}`, which needs Anki 2.1.20+ and a
system voice for `en_GB`. If yours has none, Anki says so on the card; filling
`AudioUK` in by hand is the fix. Recordings are stored as
`deckhand-<word>-<accent>.mp3`, so redrafting a word replaces its audio instead
of leaving copies behind.

The dictionary API drops requests now and then, so a lookup is retried once
before deckhand gives up. If a draft still shows no recording for a word you
expect to have one, **Redraft** asks again — the miss is usually the API, not
the word.

Set `DECKHAND_AUDIO=0` to skip the lookup entirely. Cards then rely on the
synthesised British voice, and nothing but generation leaves your machine.

## Configuration

All optional — see `.env.example`. Values are read from the environment.

| Variable | Default |
|---|---|
| `DECKHAND_DECK` | `Deckhand` |
| `DECKHAND_MODEL_NAME` | `Deckhand English` |
| `DECKHAND_MODEL` | `claude-haiku-4-5` |
| `DECKHAND_AUDIO` | `1` — set `0` to skip pronunciation lookups |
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
