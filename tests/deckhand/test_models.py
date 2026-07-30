import pytest
from pydantic import ValidationError

from deckhand.models import FIELD_NAMES, Card


def test_to_anki_fields_matches_note_type_field_order():
    card = Card(
        word="replenish",
        pos="verb",
        ipa="/rɪˈplenɪʃ/",
        definition="to fill something up again",
        example1="Allow me to replenish your glass.",
        example2="We replenished our stocks.",
    )

    fields = card.to_anki_fields()

    assert tuple(fields) == FIELD_NAMES
    assert fields["Word"] == "replenish"
    assert fields["Example2"] == "We replenished our stocks."


def test_optional_fields_default_to_empty_strings():
    card = Card(word="replenish", definition="to fill up again")

    assert card.to_anki_fields() == {
        "Word": "replenish",
        "POS": "",
        "IPA": "",
        "Definition": "to fill up again",
        "Example1": "",
        "Example2": "",
        "Source": "",
        "AudioUK": "",
        "AudioUS": "",
    }


def test_surrounding_whitespace_is_stripped():
    card = Card(word="  replenish\n", definition="  to fill up again  ")

    assert card.word == "replenish"
    assert card.definition == "to fill up again"


@pytest.mark.parametrize(
    ("word", "definition"),
    [("", "a definition"), ("   ", "a definition"), ("replenish", ""), ("replenish", "  ")],
)
def test_word_and_definition_are_required(word, definition):
    with pytest.raises(ValidationError):
        Card(word=word, definition=definition)
