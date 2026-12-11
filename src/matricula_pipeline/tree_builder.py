"""Build a cautious, reviewable family graph from extracted register records."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from matricula_pipeline.heuristics import RecordMatch, compare_records
from matricula_pipeline.models import Person, Relationship, VitalRecord

_YEAR = re.compile(r"\b(?:1[5-9]\d{2}|20\d{2})\b")


@dataclass
class FamilyTree:
    people: list[Person] = field(default_factory=list)
    relationships: list[Relationship] = field(default_factory=list)
    possible_matches: list[RecordMatch] = field(default_factory=list)
    skipped_record_indices: list[int] = field(default_factory=list)


def _person_label(person: Person) -> str:
    return " ".join(part for part in (person.name, person.surname) if part).casefold()


def _record_birth_year(record: VitalRecord) -> int | None:
    if record.record_type != "birth" or not record.date:
        return None
    match = _YEAR.search(record.date)
    return int(match.group()) if match else None


def _mentioned_person(
    label: str,
    people: list[Person],
    records_by_person: dict[str, list[int]],
    records: list[VitalRecord],
    *,
    child_record: VitalRecord,
) -> tuple[Person, bool]:
    normalized_label = " ".join(label.casefold().split())
    candidates: list[tuple[Person, bool, list[int]]] = []
    for candidate in people:
        if fuzz.WRatio(normalized_label, _person_label(candidate)) < 98:
            continue
        chronology_conflict = False
        child_year = _record_birth_year(child_record)
        candidate_birth_years = [
            year
            for record_index in records_by_person.get(candidate.id, [])
            if (year := _record_birth_year(records[record_index])) is not None
        ]
        if child_year is not None and candidate_birth_years:
            age = child_year - min(candidate_birth_years)
            chronology_conflict = not 12 <= age <= 100
        candidates.append(
            (candidate, chronology_conflict, records_by_person.get(candidate.id, []))
        )
    if len(candidates) == 1 and not candidates[0][1]:
        candidate, _, candidate_record_indices = candidates[0]
        evidence_needs_review = not candidate_record_indices or any(
            records[index].review_status != "verified"
            for index in candidate_record_indices
        )
        return candidate, evidence_needs_review

    # Keep a mentioned identity separate if resolving it would require guessing.
    person = Person(
        id=f"mention-{len(people) + 1:04d}",
        name=label.strip(),
    )
    people.append(person)
    return person, True


def build_tree(records: Iterable[VitalRecord]) -> FamilyTree:
    """Create people and family links without silently merging weak matches.

    Parent relationships point from parent to child. Spouse relationships are
    represented once per pair. Any unresolved or contradictory inference is
    marked for review rather than being treated as a verified fact.
    """
    items = list(records)
    tree = FamilyTree()
    representatives: dict[str, int] = {}
    records_by_person: dict[str, list[int]] = {}
    record_person: dict[int, Person] = {}

    for index, record in enumerate(items):
        if not record.person_name:
            tree.skipped_record_indices.append(index)
            continue

        matches: list[tuple[Person, RecordMatch]] = []
        for person in tree.people:
            representative_index = representatives.get(person.id)
            if representative_index is None:
                continue
            comparison = compare_records(
                items[representative_index],
                record,
                left_index=representative_index,
                right_index=index,
            )
            if comparison.matched:
                matches.append((person, comparison))
            elif comparison.needs_review:
                tree.possible_matches.append(comparison)

        matched_people = {person.id: person for person, _ in matches}
        if len(matched_people) == 1:
            person = next(iter(matched_people.values()))
        else:
            person = Person(
                id=f"person-{len(representatives) + 1:04d}",
                name=record.person_name,
                surname=record.surname,
            )
            tree.people.append(person)
            representatives[person.id] = index
            records_by_person[person.id] = []
            if len(matched_people) > 1:
                tree.possible_matches.extend(match for _, match in matches)
        records_by_person[person.id].append(index)
        record_person[index] = person

    seen_relationships: set[tuple[str, str, str]] = set()
    for index, record in enumerate(items):
        child = record_person.get(index)
        if child is None:
            continue
        base_needs_review = record.review_status != "verified"

        for parent_name in (record.father_name, record.mother_name):
            if not parent_name or not parent_name.strip():
                continue
            parent, unresolved = _mentioned_person(
                parent_name,
                tree.people,
                records_by_person,
                items,
                child_record=record,
            )
            edge = (parent.id, child.id, "parent")
            if edge not in seen_relationships:
                tree.relationships.append(
                    Relationship(
                        person_id=parent.id,
                        related_person_id=child.id,
                        kind="parent",
                        needs_review=base_needs_review or unresolved,
                    )
                )
                seen_relationships.add(edge)

        if record.spouse_name and record.spouse_name.strip():
            spouse, unresolved = _mentioned_person(
                record.spouse_name,
                tree.people,
                records_by_person,
                items,
                child_record=record,
            )
            if spouse.id != child.id:
                lower_id, higher_id = sorted((child.id, spouse.id))
                edge = (lower_id, higher_id, "spouse")
                if edge not in seen_relationships:
                    tree.relationships.append(
                        Relationship(
                            person_id=child.id,
                            related_person_id=spouse.id,
                            kind="spouse",
                            needs_review=base_needs_review or unresolved,
                        )
                    )
                    seen_relationships.add(edge)

    return tree
