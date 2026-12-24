from pydantic import BaseModel, Field


class Sentence(BaseModel):
    text: str = Field(min_length=1)
    source: int  # number of the article sentence it rests on


class ShortSummary(BaseModel):
    title: str = Field(min_length=1)
    summary: list[Sentence] = Field(min_length=1, max_length=4)
    importance: int = Field(ge=1, le=5)
