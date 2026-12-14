"""Strict provider schemas; reference integrity is handled separately."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


EntityType = Literal["human", "animal", "creature", "group", "object", "unknown"]
IdentityScope = Literal["individual", "generic", "collective", "unspecified"]


class Character(StrictModel):
    id: Annotated[str, Field(pattern=r"^ch_[a-z0-9]+(?:_[a-z0-9]+)*$")]
    name: str
    aliases: list[str]
    role: Literal["protagonist", "antagonist", "supporting", "minor"]
    description: str
    arc: str
    entity_type: EntityType = "unknown"
    identity_scope: IdentityScope = "unspecified"
    # Full name of a real, documented person (as in Wikipedia); empty for fictional characters.
    real_person: str | None = ""


class Location(StrictModel):
    id: Annotated[str, Field(pattern=r"^loc_[a-z0-9]+(?:_[a-z0-9]+)*$")]
    name: str
    int_ext: Literal["INT", "EXT", "INT/EXT"]
    description: str
    # Some provider replies include aliases; location links still use the canonical ID.
    aliases: list[str] = Field(default_factory=list, exclude=True)
    # Older registry instructions could also place character metadata on locations.
    entity_type: EntityType = Field(default="unknown", exclude=True)
    identity_scope: IdentityScope = Field(default="unspecified", exclude=True)


class Prop(StrictModel):
    id: Annotated[str, Field(pattern=r"^pr_[a-z0-9]+(?:_[a-z0-9]+)*$")]
    name: str
    importance: str
    # Accept descriptive text emitted by the provider without changing the registry wire.
    description: str = Field(default="", exclude=True)


class Registry(StrictModel):
    title: str
    logline: str
    genre: str
    characters: list[Character]
    locations: list[Location]
    props: list[Prop]


class Scene(StrictModel):
    index: int
    heading: str
    location_id: str
    time_of_day: str
    character_ids: list[str]
    summary: str
    mood: str
    duration_sec: Annotated[int, Field(ge=0)]


class Breakdown(StrictModel):
    scenes: list[Scene] = Field(min_length=1)
