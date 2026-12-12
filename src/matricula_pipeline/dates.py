"""Calendar values that retain missing components and historical qualifiers."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from typing import Literal, TypedDict

DateQualifier = Literal["exact", "about", "before", "after", "range"]
DATE_QUALIFIERS: dict[DateQualifier, str] = {
    "exact": "Brez približnosti",
    "about": "Približno",
    "before": "Pred",
    "after": "Po",
    "range": "Razpon",
}


class InvalidDate(ValueError):
    """The supplied components do not represent a valid partial date."""


class PartialDateData(TypedDict):
    year: int
    month: int | None
    day: int | None


class DateData(TypedDict):
    qualifier: DateQualifier
    start: PartialDateData
    end: PartialDateData | None


@dataclass(frozen=True)
class PartialDate:
    year: int
    month: int | None = None
    day: int | None = None

    def __post_init__(self) -> None:
        if self.day is not None and self.month is None:
            raise InvalidDate("Za dan vnesi tudi mesec.")
        try:
            date(
                self.year,
                self.month if self.month is not None else 1,
                self.day if self.day is not None else 1,
            )
        except ValueError as error:
            raise InvalidDate("Vnesi veljaven koledarski datum.") from error

    @property
    def display(self) -> str:
        if self.day is not None:
            return f"{self.day:02d}.{self.month:02d}.{self.year:04d}"
        if self.month is not None:
            return f"{self.month:02d}.{self.year:04d}"
        return str(self.year)

    def earliest(self) -> date:
        return date(self.year, self.month or 1, self.day or 1)

    def latest(self) -> date:
        month = self.month or 12
        return date(self.year, month, self.day or monthrange(self.year, month)[1])

    def to_data(self) -> PartialDateData:
        return {"year": self.year, "month": self.month, "day": self.day}


@dataclass(frozen=True)
class GenealogicalDate:
    start: PartialDate
    qualifier: DateQualifier = "exact"
    end: PartialDate | None = None

    def __post_init__(self) -> None:
        if self.qualifier == "range":
            if self.end is None:
                raise InvalidDate("Za razpon vnesi začetni in končni datum.")
            if self.start.earliest() > self.end.latest():
                raise InvalidDate("Začetek razpona ne sme biti za njegovim koncem.")
        elif self.end is not None:
            raise InvalidDate("Končni datum vnesi samo za razpon.")

    @property
    def display(self) -> str:
        if self.end is not None:
            return f"{self.start.display}–{self.end.display}"
        prefix = {"exact": "", "about": "okoli ", "before": "pred ", "after": "po "}
        return prefix[self.qualifier] + self.start.display

    def to_data(self) -> DateData:
        return {
            "qualifier": self.qualifier,
            "start": self.start.to_data(),
            "end": self.end.to_data() if self.end else None,
        }
