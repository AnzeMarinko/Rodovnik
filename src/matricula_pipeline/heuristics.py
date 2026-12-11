"""Conservative record matching and reproducible parish-register crops."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from rapidfuzz import fuzz

from matricula_pipeline.models import VitalRecord

_YEAR = re.compile(r"\b(?:1[5-9]\d{2}|20\d{2})\b")
_SAFE_PART = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class RecordMatch:
    """Comparison of two records; `matched` is deliberately hard to satisfy."""

    left_index: int
    right_index: int
    score: float
    matched: bool
    needs_review: bool
    reasons: tuple[str, ...]


def _normalize(value: str | None) -> str:
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", ascii_text).split())


def _name_similarity(left: VitalRecord, right: VitalRecord) -> float:
    left_given = _normalize(left.person_name)
    right_given = _normalize(right.person_name)
    left_surname = _normalize(left.surname)
    right_surname = _normalize(right.surname)
    scores: list[tuple[float, float]] = []
    if left_given and right_given:
        scores.append((0.65, float(fuzz.WRatio(left_given, right_given))))
    if left_surname and right_surname:
        scores.append((0.35, float(fuzz.WRatio(left_surname, right_surname))))
    if not scores:
        return 0.0
    available_weight = sum(weight for weight, _ in scores)
    return sum(weight * score for weight, score in scores) / available_weight


def _year(value: str | None) -> int | None:
    if not value:
        return None
    match = _YEAR.search(value)
    return int(match.group()) if match else None


def _chronology_conflict(left: VitalRecord, right: VitalRecord) -> str | None:
    left_year = _year(left.date)
    right_year = _year(right.date)
    if left_year is None or right_year is None:
        return None
    types = {left.record_type, right.record_type}

    if left.record_type == right.record_type:
        if abs(left_year - right_year) > 2:
            return f"{left.record_type} dates differ by more than two years"
        return None

    if types == {"birth", "death"}:
        birth_year = left_year if left.record_type == "birth" else right_year
        death_year = left_year if left.record_type == "death" else right_year
        if death_year < birth_year or death_year - birth_year > 120:
            return "birth and death dates are incompatible"
    elif types == {"birth", "marriage"}:
        birth_year = left_year if left.record_type == "birth" else right_year
        marriage_year = left_year if left.record_type == "marriage" else right_year
        age_at_marriage = marriage_year - birth_year
        if not 12 <= age_at_marriage <= 90:
            return "birth and marriage dates are incompatible"
    elif types == {"marriage", "death"}:
        marriage_year = left_year if left.record_type == "marriage" else right_year
        death_year = left_year if left.record_type == "death" else right_year
        if death_year < marriage_year:
            return "death predates marriage"
    return None


def _location_conflict(left: VitalRecord, right: VitalRecord) -> str | None:
    left_places = [
        _normalize(value) for value in (left.parish, left.village) if value
    ]
    right_places = [
        _normalize(value) for value in (right.parish, right.village) if value
    ]
    if not left_places or not right_places:
        return None
    # Parish names are stronger evidence than village names; migrations remain
    # possible, so location discrepancies prevent automatic merging.
    parish_similarity = float(fuzz.WRatio(_normalize(left.parish), _normalize(right.parish)))
    village_similarity = (
        float(fuzz.WRatio(_normalize(left.village), _normalize(right.village)))
        if left.village and right.village
        else 100.0
    )
    if parish_similarity < 70 or village_similarity < 70:
        return "parish or village differs"
    return None


def compare_records(
    left: VitalRecord,
    right: VitalRecord,
    *,
    left_index: int = 0,
    right_index: int = 1,
    match_threshold: float = 94,
    review_threshold: float = 72,
) -> RecordMatch:
    """Compare likely identities while vetoing contradictory dates or places."""
    score = _name_similarity(left, right)
    reasons: list[str] = []
    if not left.person_name or not right.person_name:
        reasons.append("one or both records lack a given name")
    if not left.surname or not right.surname:
        reasons.append("one or both records lack a surname")

    chronology = _chronology_conflict(left, right)
    location = _location_conflict(left, right)
    conflicts = [reason for reason in (chronology, location) if reason]
    reasons.extend(conflicts)

    has_full_name = bool(
        left.person_name and right.person_name and left.surname and right.surname
    )
    matched = (
        has_full_name
        and score >= match_threshold
        and not conflicts
        and bool(left.date or right.date)
    )
    if score < match_threshold and score >= review_threshold:
        reasons.append("name similarity is below the automatic-match threshold")
    if not left.date and not right.date:
        reasons.append("no record date supports the match")
    if conflicts:
        reasons.append("contradictory evidence prevents an automatic match")

    return RecordMatch(
        left_index=left_index,
        right_index=right_index,
        score=round(score, 2),
        matched=matched,
        needs_review=bool(conflicts) or (not matched and score >= review_threshold),
        reasons=tuple(reasons),
    )


def find_record_matches(
    records: Iterable[VitalRecord],
    *,
    match_threshold: float = 94,
    review_threshold: float = 72,
) -> list[RecordMatch]:
    """Return possible duplicate-person pairs in stable input order."""
    items = list(records)
    matches: list[RecordMatch] = []
    for left_index, left in enumerate(items):
        for right_index in range(left_index + 1, len(items)):
            result = compare_records(
                left,
                items[right_index],
                left_index=left_index,
                right_index=right_index,
                match_threshold=match_threshold,
                review_threshold=review_threshold,
            )
            if result.matched or result.needs_review:
                matches.append(result)
    return matches


def _slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore")
    slug = _SAFE_PART.sub("-", normalized.decode("ascii").lower()).strip("-")
    return slug or "parish"


def generate_crop(
    image: Image.Image | str | Path,
    box: tuple[int, int, int, int],
    *,
    parish: str,
    record_type: str,
    page_number: str | int,
    record_index: int,
    data_dir: str | Path = "data",
) -> str:
    """Save a page region under data/crops and return its model-safe path.

    `data_dir` is the configured data directory on disk; the returned path is
    the stable project-relative path stored in :class:`VitalRecord`.
    """
    if record_type not in {"birth", "marriage", "death"}:
        raise ValueError(f"Unsupported record type: {record_type}")
    if record_index < 1:
        raise ValueError("record_index must be positive")
    if not str(page_number).strip():
        raise ValueError("page_number must not be empty")

    opened_here = not isinstance(image, Image.Image)
    page_image = Image.open(image) if opened_here else image
    try:
        x0, y0, x1, y1 = box
        width, height = page_image.size
        if x0 < 0 or y0 < 0 or x1 > width or y1 > height or x1 <= x0 or y1 <= y0:
            raise ValueError("Crop box must be a non-empty region inside the image")
        crop = page_image.crop(box).convert("RGB")

        page_slug = _slug(str(page_number))
        filename = f"{page_slug}_{record_index:03d}.jpg"
        relative_path = Path("data") / "crops" / _slug(parish) / record_type / filename
        output_path = Path(data_dir) / "crops" / _slug(parish) / record_type / filename
        output_path.parent.mkdir(parents=True, exist_ok=True)
        crop.save(output_path, format="JPEG", quality=95)
        return relative_path.as_posix()
    finally:
        if opened_here:
            page_image.close()
