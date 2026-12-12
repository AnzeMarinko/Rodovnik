"""Current tree and person values used by the manual entry flow."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .dates import GenealogicalDate

EventType = Literal["birth", "death"]
EVENT_TYPES: dict[EventType, str] = {
    "birth": "Rojstvo",
    "death": "Smrt",
}


@dataclass(frozen=True)
class ExtraField:
    label: str
    value: str


@dataclass(frozen=True)
class Tree:
    id: int
    name: str
    person_count: int
    icon: str = "tree"
    color: str = "green"


@dataclass(frozen=True)
class PersonData:
    given_name: str
    surname: str
    description: str
    sex: str = ""
    occupation: str = ""
    residence: str = ""
    initial_events: tuple[EventData, ...] = ()
    preferred_name: str = ""
    name_variants: tuple[str, ...] = ()
    extra_fields: tuple[ExtraField, ...] = ()

    @property
    def display_name(self) -> str:
        return self.preferred_name or " ".join(
            part for part in (self.given_name, self.surname) if part
        )

    @property
    def initials(self) -> str:
        return "".join(part[0] for part in self.display_name.split()[:2]).upper()


@dataclass(frozen=True, kw_only=True)
class Person(PersonData):
    tree_id: int
    id: int


@dataclass(frozen=True)
class EventData:
    event_type: EventType
    date: GenealogicalDate | None = None
    place: str = ""
    description: str = ""
    extra_fields: tuple[ExtraField, ...] = ()

    @property
    def label(self) -> str:
        return EVENT_TYPES[self.event_type]


@dataclass(frozen=True, kw_only=True)
class PersonEvent(EventData):
    tree_id: int
    person_id: int
    id: int
