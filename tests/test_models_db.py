from pathlib import Path

import pytest
from pydantic import ValidationError

from matricula_pipeline.db import Database
from matricula_pipeline.models import VitalRecord


def record() -> VitalRecord:
    return VitalRecord(
        parish="Šentvid",
        book_name="Krstna knjiga",
        page_number="12",
        crop_image_path="data/crops/Šentvid/krsti/12_1.jpg",
        record_type="birth",
    )


def test_record_requires_provenance() -> None:
    with pytest.raises(ValidationError):
        VitalRecord.model_validate({"record_type": "birth"})


@pytest.mark.parametrize(
    "path", ["/tmp/crop.jpg", "data/crops/../raw/page.jpg", "data/raw/p.jpg"]
)
def test_record_rejects_unsafe_crop_paths(path: str) -> None:
    with pytest.raises(ValidationError):
        VitalRecord.model_validate({**record().model_dump(), "crop_image_path": path})


def test_round_trip_and_update(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    original = record()
    record_id = db.save_record(original)
    original.review_status = "verified"
    db.save_record(original, record_id)
    assert db.get_record(record_id) == original
    assert db.list_records() == [(record_id, original)]
    with pytest.raises(KeyError):
        db.save_record(original, 999)
