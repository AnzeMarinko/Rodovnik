import pytest

from matricula_pipeline.gedcom_io import (
    GedcomDocument,
    GedcomFamily,
    GedcomIndividual,
    GedcomSource,
    SourceCitation,
    export_gedcom,
    parse_gedcom,
)
from matricula_pipeline.models import VitalRecord


@pytest.mark.parametrize("version", ["5.5.1", "7.0"])
def test_gedcom_round_trip_preserves_people_families_and_sources(version: str) -> None:
    document = GedcomDocument(
        individuals=[
            GedcomIndividual(
                individual_id="I1",
                name="Janez",
                surname="Novak",
                sex="M",
                birth_date="12 MAR 1900",
                birth_place="Šentvid",
                marriage_date="1923",
                marriage_place="Šentvid",
                source_citations=[
                    SourceCitation(
                        source_id="S1",
                        page="42",
                        text="Birth entry",
                        event="birth",
                    ),
                    SourceCitation(
                        title="Poročna knjiga",
                        page="7",
                        event="marriage",
                    ),
                ],
            ),
            GedcomIndividual(individual_id="I2", name="Ana", surname="Kovač", sex="F"),
            GedcomIndividual(individual_id="I3", name="Maja", surname="Novak"),
        ],
        families=[
            GedcomFamily(
                family_id="F1",
                husband_id="I1",
                wife_id="I2",
                child_ids=("I3",),
            )
        ],
        sources=[
            GedcomSource(
                source_id="S1",
                title="Krstna knjiga",
                author="Parish archive",
                publication="Volume 2",
                url="https://example.test/book/2",
                notes=("Archive collection",),
            )
        ],
    )
    serialized = export_gedcom(document, version=version)
    restored = parse_gedcom(serialized)

    assert restored.version == version
    assert [
        (
            person.individual_id,
            person.name,
            person.surname,
            person.sex,
            person.birth_date,
            person.birth_place,
            person.death_date,
            person.death_place,
            person.marriage_date,
            person.marriage_place,
        )
        for person in restored.individuals
    ] == [
        (
            person.individual_id,
            person.name,
            person.surname,
            person.sex,
            person.birth_date,
            person.birth_place,
            person.death_date,
            person.death_place,
            person.marriage_date,
            person.marriage_place,
        )
        for person in document.individuals
    ]
    citation = restored.individuals[0].source_citations[0]
    assert citation.source_id == "S1"
    assert citation.title == "Krstna knjiga"
    assert citation.page == "42"
    assert citation.text == "Birth entry"
    assert citation.url == "https://example.test/book/2"
    assert citation.event == "birth"
    assert restored.individuals[0].source_citations[1] == SourceCitation(
        title="Poročna knjiga",
        page="7",
        event="marriage",
    )
    assert restored.families == document.families
    assert restored.sources == document.sources
    assert [(edge.person_id, edge.related_person_id, edge.kind) for edge in restored.relationships] == [
        ("I1", "I2", "spouse"),
        ("I1", "I3", "parent"),
        ("I2", "I3", "parent"),
    ]


def test_vital_record_export_keeps_explicit_provenance_without_source_ids() -> None:
    record = VitalRecord(
        parish="Šentvid",
        book_name="Krstna knjiga",
        page_number="12",
        crop_image_path="data/crops/Šentvid/krsti/12_1.jpg",
        source_url="https://example.test/record",
        record_type="birth",
        date="12 March 1900",
        person_name="Janez",
        surname="Novak",
        raw_transcription="Entry text",
    )
    document = GedcomDocument.from_vital_records([record])
    assert document.sources == []
    assert document.individuals[0].source_citations[0].source_id is None

    restored = parse_gedcom(export_gedcom(document, version="7.0"))
    individual = restored.individuals[0]
    citation = individual.source_citations[0]
    assert individual.birth_date == "12 March 1900"
    assert citation.title == "Krstna knjiga"
    assert citation.page == "12"
    assert citation.url == "https://example.test/record"
    assert citation.text == "Entry text"
    assert citation.parish == "Šentvid"
    assert citation.crop_path == "data/crops/Šentvid/krsti/12_1.jpg"
    assert restored.sources == []


def test_export_does_not_create_source_provenance() -> None:
    document = GedcomDocument(
        individuals=[GedcomIndividual(individual_id="I1", name="Janez")]
    )
    restored = parse_gedcom(export_gedcom(document))
    assert restored.sources == []
    assert restored.individuals[0].source_citations == []


def test_export_rejects_relationships_without_explicit_family_roles() -> None:
    from matricula_pipeline.models import Person, Relationship

    document = GedcomDocument.from_people(
        [Person(id="I1", name="A"), Person(id="I2", name="B")],
        [Relationship(person_id="I1", related_person_id="I2", kind="parent")],
    )
    with pytest.raises(ValueError, match="invent HUSB/WIFE"):
        export_gedcom(document)


def test_parser_does_not_invent_names_or_provenance() -> None:
    document = parse_gedcom(
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 7.0\n"
        "0 @I1@ INDI\n"
        "1 BIRT\n"
        "2 DATE 1900\n"
        "0 TRLR\n"
    )
    assert document.individuals[0].name is None
    assert document.individuals[0].as_person() is None
    assert document.individuals[0].source_citations == []
    assert document.sources == []
