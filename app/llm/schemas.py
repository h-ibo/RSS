from pydantic import BaseModel, Field


class Sentence(BaseModel):
    text: str = Field(min_length=1)
    source: int  # number of the article sentence it rests on


class ShortSummary(BaseModel):
    title: str = Field(min_length=1)
    summary: list[Sentence] = Field(min_length=1, max_length=4)
    importance: int = Field(ge=1, le=5)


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
        "importance": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
    },
    "required": ["title", "summary", "importance"],
    "additionalProperties": False,
}
