from pydantic import BaseModel, Field, field_validator

# Field order matters: the first field is the one Anki uses for duplicate
# detection, and it drives the order passed to createModel.
FIELD_NAMES = ("Word", "POS", "IPA", "Definition", "Example1", "Example2", "Source")


class Card(BaseModel):
    """One English vocabulary note.

    Shared by the generator, the edit form, and the AnkiConnect payload, so the
    six fields are defined exactly once.
    """

    word: str = Field(min_length=1)
    pos: str = ""
    ipa: str = ""
    definition: str = Field(min_length=1)
    example1: str = ""
    example2: str = ""
    source: str = ""

    @field_validator("*", mode="before")
    @classmethod
    def strip_whitespace(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    def to_anki_fields(self) -> dict[str, str]:
        return dict(
            zip(
                FIELD_NAMES,
                (
                    self.word,
                    self.pos,
                    self.ipa,
                    self.definition,
                    self.example1,
                    self.example2,
                    self.source,
                ),
                strict=True,
            )
        )
