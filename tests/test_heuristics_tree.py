from pathlib import Path

import pytest
from PIL import Image

from matricula_pipeline.heuristics import (
    compare_records,
    find_record_matches,
    generate_crop,
)
from matricula_pipeline.models import VitalRecord
from matricula_pipeline.tree_builder import build_tree


def record(**overrides: object) -> VitalRecord:
    data: dict[str, object] = {
        "parish": "Šentvid",
        "book_name": "Krstna knjiga",
        "page_number": "12",
        "crop_image_path": "data/crops/Šentvid/krsti/12_1.jpg",
        "record_type": "birth",
        "date": "12 March 1900",
        "person_name": "Janez",
        "surname": "Novak",
        "village": "Šentvid",
    }
    data.update(overrides)
    return VitalRecord.model_validate(data)


def test_record_matching_requires_identity_and_consistent_evidence() -> None:
    birth = record()
    death = record(record_type="death", date="1972", person_name="Janez", surname="Novak")
    result = compare_records(birth, death)
    assert result.matched
    assert not result.needs_review

    conflict = record(
        record_type="death",
        date="1890",
        parish="Maribor",
        village="Maribor",
    )
    result = compare_records(birth, conflict)
    assert not result.matched
    assert result.needs_review
    assert any("incompatible" in reason for reason in result.reasons)
    assert any("differs" in reason for reason in result.reasons)


def test_missing_dates_are_review_candidates_not_automatic_matches() -> None:
    first = record(date=None)
    second = record(date=None, record_type="death")
    matches = find_record_matches([first, second])
    assert len(matches) == 1
    assert not matches[0].matched
    assert matches[0].needs_review
    assert "no record date supports the match" in matches[0].reasons


def test_generate_crop_creates_model_relative_path_and_valid_image() -> None:
    crop_path = Path("data/crops/test-parish/birth/12_001.jpg")
    try:
        relative = generate_crop(
            Image.new("RGB", (20, 10), (200, 30, 40)),
            (2, 1, 12, 8),
            parish="Test Parish",
            record_type="birth",
            page_number=12,
            record_index=1,
        )
        assert relative == crop_path.as_posix()
        with Image.open(crop_path) as crop:
            assert crop.size == (10, 7)
            pixel = crop.getpixel((0, 0))
            assert isinstance(pixel, tuple)
            assert pixel[0] > 150
    finally:
        crop_path.unlink(missing_ok=True)
        for directory in (
            crop_path.parent,
            crop_path.parent.parent,
            crop_path.parent.parent.parent,
        ):
            try:
                directory.rmdir()
            except OSError:
                pass


def test_generate_crop_rejects_out_of_bounds_boxes() -> None:
    with pytest.raises(ValueError, match="inside the image"):
        generate_crop(
            Image.new("RGB", (10, 10)),
            (0, 0, 11, 5),
            parish="Test Parish",
            record_type="birth",
            page_number="1",
            record_index=1,
        )


def test_tree_builder_merges_strong_matches_and_flags_unresolved_parents() -> None:
    records = [
        record(father_name="Anton Novak"),
        record(
            record_type="death",
            date="1972",
            father_name="Anton Novak",
        ),
    ]
    tree = build_tree(records)
    assert len(tree.people) == 2  # one subject and one mentioned father
    assert len(tree.relationships) == 1
    assert tree.relationships[0].kind == "parent"
    assert tree.relationships[0].needs_review
    assert tree.relationships[0].related_person_id == "person-0001"
    assert not tree.skipped_record_indices
    assert tree.possible_matches == []
