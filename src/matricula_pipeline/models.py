"""Validated genealogy records and source provenance."""

from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class VitalRecord(BaseModel):
    model_config = ConfigDict(
        extra="forbid", validate_assignment=True, str_strip_whitespace=True
    )

    parish: str = Field(min_length=1)
    book_name: str = Field(min_length=1)
    page_number: str = Field(min_length=1)
    crop_image_path: str = Field(min_length=1)
    source_url: str | None = None
    record_type: Literal["birth", "marriage", "death"]
    date: str | None = None
    person_name: str | None = None
    surname: str | None = None
    father_name: str | None = None
    mother_name: str | None = None
    mother_maiden_surname: str | None = None
    spouse_name: str | None = None
    house_number: str | None = None
    village: str | None = None
    godparents_or_witnesses: str | None = None
    raw_transcription: str | None = None
    translated_sl: str | None = None
    confidence_score: float | None = Field(default=None, ge=0, le=1)
    review_status: Literal["unverified", "verified", "rejected"] = "unverified"

    @field_validator("page_number", mode="before")
    @classmethod
    def normalize_page(cls, value: object) -> object:
        return (
            str(value)
            if isinstance(value, int) and not isinstance(value, bool)
            else value
        )

    @field_validator("crop_image_path")
    @classmethod
    def validate_crop_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (
            path.is_absolute()
            or ".." in path.parts
            or "\\" in value
            or path.parts[:2] != ("data", "crops")
            or len(path.parts) < 3
        ):
            raise ValueError("Crop path must be a relative path under data/crops")
        return value


class Person(BaseModel):
    id: str
    name: str
    surname: str | None = None


class Relationship(BaseModel):
    person_id: str
    related_person_id: str
    kind: Literal["parent", "spouse"]
    needs_review: bool = False
