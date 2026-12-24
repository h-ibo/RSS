from typing import Literal, get_args

from pydantic import BaseModel, Field

# The model names a category and the code turns it into a number. Small models place news in a
# category better than on a scale, and an article cannot ask for a number.
Category = Literal[
    "attack_or_breach", "critical_hole", "update_or_scam", "general", "opinion_or_ad"
]
CATEGORIES = get_args(Category)  # the most important first


class Sentence(BaseModel):
    text: str = Field(min_length=1)
    source: int  # number of the article sentence it rests on


class ShortSummary(BaseModel):
    title: str = Field(min_length=1)
    summary: list[Sentence] = Field(min_length=1, max_length=4)
    category: Category

    @property
    def importance(self) -> int:
        """From 5, the most important, to 1."""
        return len(CATEGORIES) - CATEGORIES.index(self.category)


# The same shape for the API providers. Their structured outputs refuse length and range limits,
# and want closed objects; Pydantic checks the limits afterwards.
API_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "source": {"type": "integer"}},
                "required": ["text", "source"],
                "additionalProperties": False,
            },
        },
        "category": {"type": "string", "enum": list(CATEGORIES)},
    },
    "required": ["title", "summary", "category"],
    "additionalProperties": False,
}
