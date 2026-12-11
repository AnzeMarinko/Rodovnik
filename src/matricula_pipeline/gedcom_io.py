"""Import and export the supported, source-preserving GEDCOM subset.

Supported data: GEDCOM 5.5.1/7.0 headers, individuals (name, sex, birth and
death dates/places, and `EVEN TYPE marriage`), families (HUSB/WIFE/CHIL links),
and source records and citations (title, author, publication, page, text, URL
and notes). Other tags, family-level events/citations, multimedia, submitter
data, alternate names, and GEDCOM extensions are not retained. Some application
provenance (parish and crop path) is carried in plain NOTE text. Import/export
does not synthesize source citations or source records. Export returns plaintext;
the caller is responsible for storing sensitive genealogy data securely.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from matricula_pipeline.models import Person, Relationship, VitalRecord

_LINE = re.compile(
    r"^(?P<level>\d+)\s+(?:(?P<xref>@[^@\s]+@)\s+)?"
    r"(?P<tag>[A-Za-z0-9_]+)(?:\s+(?P<value>.*))?$"
)
_XREF = re.compile(r"^[A-Za-z0-9_]+$")
_NAME = re.compile(r"^\s*(.*?)\s*/([^/]*)/\s*(.*?)\s*$")


@dataclass(frozen=True)
class SourceCitation:
    source_id: str | None = None
    title: str | None = None
    page: str | None = None
    text: str | None = None
    url: str | None = None
    event: str | None = None
    parish: str | None = None
    crop_path: str | None = None


@dataclass(frozen=True)
class GedcomSource:
    source_id: str
    title: str | None = None
    author: str | None = None
    publication: str | None = None
    url: str | None = None
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class GedcomFamily:
    family_id: str
    husband_id: str | None = None
    wife_id: str | None = None
    child_ids: tuple[str, ...] = ()


@dataclass
class GedcomIndividual:
    individual_id: str
    name: str | None = None
    surname: str | None = None
    sex: str | None = None
    birth_date: str | None = None
    birth_place: str | None = None
    death_date: str | None = None
    death_place: str | None = None
    marriage_date: str | None = None
    marriage_place: str | None = None
    source_citations: list[SourceCitation] = field(default_factory=list)

    def as_person(self) -> Person | None:
        """Return the existing app model when this individual has a name."""
        if not self.name:
            return None
        return Person(id=self.individual_id, name=self.name, surname=self.surname)


@dataclass
class GedcomDocument:
    individuals: list[GedcomIndividual] = field(default_factory=list)
    families: list[GedcomFamily] = field(default_factory=list)
    sources: list[GedcomSource] = field(default_factory=list)
    relationships: list[Relationship] = field(default_factory=list)
    version: str | None = None

    @classmethod
    def from_people(
        cls,
        people: Iterable[Person],
        relationships: Iterable[Relationship] = (),
    ) -> GedcomDocument:
        """Adapt the existing person/relationship models without adding facts."""
        items = list(people)
        if len({person.id for person in items}) != len(items):
            raise ValueError("Person IDs must be unique")
        id_map: dict[str, str] = {}
        used_ids: set[str] = set()
        individuals: list[GedcomIndividual] = []
        next_generated_id = 1
        for person in items:
            target_id = person.id
            if not _valid_id(target_id) or target_id in used_ids:
                while f"I{next_generated_id}" in used_ids:
                    next_generated_id += 1
                target_id = f"I{next_generated_id}"
                next_generated_id += 1
            used_ids.add(target_id)
            id_map[person.id] = target_id
            individuals.append(
                GedcomIndividual(
                    individual_id=target_id,
                    name=person.name,
                    surname=person.surname,
                )
            )
        mapped_relationships = [
            Relationship(
                person_id=id_map.get(relation.person_id, relation.person_id),
                related_person_id=id_map.get(
                    relation.related_person_id, relation.related_person_id
                ),
                kind=relation.kind,
                needs_review=relation.needs_review,
            )
            for relation in relationships
        ]
        return cls(individuals=individuals, relationships=mapped_relationships)

    @classmethod
    def from_vital_records(
        cls, records: Iterable[VitalRecord]
    ) -> GedcomDocument:
        """Export record facts as separate individuals without fuzzy merging."""
        individuals: list[GedcomIndividual] = []
        for index, record in enumerate(records, 1):
            event = record.record_type
            citation = SourceCitation(
                title=record.book_name,
                page=record.page_number,
                text=record.raw_transcription,
                url=record.source_url,
                event=event,
                parish=record.parish,
                crop_path=record.crop_image_path,
            )
            place = record.village or record.parish
            individuals.append(
                GedcomIndividual(
                    individual_id=f"R{index}",
                    name=record.person_name,
                    surname=record.surname,
                    birth_date=record.date if event == "birth" else None,
                    birth_place=place if event == "birth" else None,
                    death_date=record.date if event == "death" else None,
                    death_place=place if event == "death" else None,
                    marriage_date=record.date if event == "marriage" else None,
                    marriage_place=place if event == "marriage" else None,
                    source_citations=[citation],
                )
            )
        return cls(individuals=individuals)


@dataclass
class _Node:
    level: int
    tag: str
    value: str | None = None
    xref: str | None = None
    children: list[_Node] = field(default_factory=list)

    def all(self, tag: str) -> list[_Node]:
        return [child for child in self.children if child.tag == tag]

    def first(self, tag: str) -> _Node | None:
        return next((child for child in self.children if child.tag == tag), None)


def _read_nodes(text: str) -> list[_Node]:
    roots: list[_Node] = []
    stack: list[_Node] = []
    for line_number, raw_line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        if not raw_line.strip():
            continue
        match = _LINE.fullmatch(raw_line)
        if not match:
            raise ValueError(f"Malformed GEDCOM line {line_number}")
        level = int(match.group("level"))
        node = _Node(
            level=level,
            tag=match.group("tag").upper(),
            value=match.group("value"),
            xref=match.group("xref"),
        )
        while stack and stack[-1].level >= level:
            stack.pop()
        if level == 0:
            roots.append(node)
        else:
            if not stack or stack[-1].level != level - 1:
                raise ValueError(f"Invalid level nesting on GEDCOM line {line_number}")
            parent = stack[-1]
            if node.tag in {"CONT", "CONC"} and parent.value is not None:
                parent.value += ("\n" if node.tag == "CONT" else "") + (node.value or "")
            else:
                parent.children.append(node)
        stack.append(node)
    return roots


def _plain_value(node: _Node | None) -> str | None:
    return node.value if node and node.value else None


def _pointer(value: str | None) -> str | None:
    if value and value.startswith("@") and value.endswith("@"):
        return value[1:-1]
    return None


def _parse_name(value: str | None) -> tuple[str | None, str | None]:
    if not value:
        return None, None
    match = _NAME.match(value)
    if match:
        name = " ".join((match.group(1) + " " + match.group(3)).split()) or None
        surname = match.group(2).strip() or None
        return name, surname
    return value.strip() or None, None


def _citation(node: _Node, event: str | None) -> SourceCitation:
    source_id = _pointer(node.value)
    inline_value = _plain_value(node)
    inline_url = (
        inline_value
        if inline_value and inline_value.startswith(("http://", "https://"))
        else None
    )
    title = None if source_id or inline_url else inline_value
    page = _plain_value(node.first("PAGE"))
    text_node = node.first("TEXT")
    if text_node is None:
        data_node = node.first("DATA")
        text_node = data_node.first("TEXT") if data_node else None
    note_values = [value for note in node.all("NOTE") if (value := _plain_value(note))]
    note_url = next(
        (value[5:] for value in note_values if value.startswith("URL: ")), None
    )
    parish = next(
        (value[8:] for value in note_values if value.startswith("Parish: ")), None
    )
    crop_path = next(
        (value[11:] for value in note_values if value.startswith("Crop path: ")),
        None,
    )
    text = _plain_value(text_node) or next(
        (
            value
            for value in note_values
            if not value.startswith(("URL: ", "Parish: ", "Crop path: "))
        ),
        None,
    )
    return SourceCitation(
        source_id=source_id,
        title=title,
        page=page,
        text=text,
        url=_plain_value(node.first("WWW")) or inline_url or note_url,
        event=event,
        parish=parish,
        crop_path=crop_path,
    )


def _source_record(node: _Node) -> GedcomSource | None:
    if not node.xref:
        return None
    source_id = node.xref.strip("@")
    url = _plain_value(node.first("WWW"))
    notes: list[str] = []
    for note in node.all("NOTE"):
        value = _plain_value(note)
        if value and value.startswith("URL: "):
            url = url or value[5:]
        elif value:
            notes.append(value)
    return GedcomSource(
        source_id=source_id,
        title=_plain_value(node.first("TITL")),
        author=_plain_value(node.first("AUTH")),
        publication=_plain_value(node.first("PUBL")),
        url=url,
        notes=tuple(notes),
    )


def parse_gedcom(text: str) -> GedcomDocument:
    """Parse the documented subset; unsupported tags are ignored."""
    roots = _read_nodes(text)
    version: str | None = None
    header = next((node for node in roots if node.tag == "HEAD"), None)
    if header:
        gedc = header.first("GEDC")
        version = _plain_value(gedc.first("VERS")) if gedc else None

    sources = [
        source
        for node in roots
        if node.tag == "SOUR" and (source := _source_record(node)) is not None
    ]
    sources_by_id = {source.source_id: source for source in sources}
    individuals: list[GedcomIndividual] = []
    individual_ids: set[str] = set()
    for node in roots:
        if node.tag != "INDI" or not node.xref:
            continue
        individual_id = node.xref.strip("@")
        individual_ids.add(individual_id)
        name, surname = _parse_name(_plain_value(node.first("NAME")))
        birth = node.first("BIRT")
        death = node.first("DEAT")
        marriage = next(
            (
                event
                for event in node.all("EVEN")
                if _plain_value(event.first("TYPE")) == "marriage"
            ),
            None,
        )
        citations: list[SourceCitation] = []
        for source_node in node.all("SOUR"):
            citations.append(_citation(source_node, None))
        for event_name, event_node in (("birth", birth), ("death", death)):
            if event_node:
                citations.extend(
                    _citation(source_node, event_name)
                    for source_node in event_node.all("SOUR")
                )
        if marriage:
            citations.extend(
                _citation(source_node, "marriage")
                for source_node in marriage.all("SOUR")
            )
        resolved: list[SourceCitation] = []
        for citation in citations:
            source = sources_by_id.get(citation.source_id or "")
            resolved.append(
                SourceCitation(
                    source_id=citation.source_id,
                    title=citation.title or (source.title if source else None),
                    page=citation.page,
                    text=citation.text,
                    url=citation.url or (source.url if source else None),
                    event=citation.event,
                    parish=citation.parish,
                    crop_path=citation.crop_path,
                )
            )
        individuals.append(
            GedcomIndividual(
                individual_id=individual_id,
                name=name,
                surname=surname,
                sex=_plain_value(node.first("SEX")),
                birth_date=_plain_value(birth.first("DATE")) if birth else None,
                birth_place=_plain_value(birth.first("PLAC")) if birth else None,
                death_date=_plain_value(death.first("DATE")) if death else None,
                death_place=_plain_value(death.first("PLAC")) if death else None,
                marriage_date=(
                    _plain_value(marriage.first("DATE")) if marriage else None
                ),
                marriage_place=(
                    _plain_value(marriage.first("PLAC")) if marriage else None
                ),
                source_citations=resolved,
            )
        )

    families: list[GedcomFamily] = []
    relationships: list[Relationship] = []
    seen_relationships: set[tuple[str, str, str]] = set()
    for node in roots:
        if node.tag != "FAM" or not node.xref:
            continue
        husband = _pointer(_plain_value(node.first("HUSB")))
        wife = _pointer(_plain_value(node.first("WIFE")))
        children = tuple(
            pointer
            for child in node.all("CHIL")
            if (pointer := _pointer(child.value)) is not None
        )
        families.append(
            GedcomFamily(
                family_id=node.xref.strip("@"),
                husband_id=husband,
                wife_id=wife,
                child_ids=children,
            )
        )
        if husband and wife and husband in individual_ids and wife in individual_ids:
            lower_id, higher_id = sorted((husband, wife))
            edge = (lower_id, higher_id, "spouse")
            if edge not in seen_relationships:
                relationships.append(
                    Relationship(
                        person_id=husband,
                        related_person_id=wife,
                        kind="spouse",
                    )
                )
                seen_relationships.add(edge)
        for parent_id in (husband, wife):
            if parent_id not in individual_ids:
                continue
            for child_id in children:
                if child_id not in individual_ids:
                    continue
                edge = (parent_id, child_id, "parent")
                if edge not in seen_relationships:
                    relationships.append(
                        Relationship(
                            person_id=parent_id,
                            related_person_id=child_id,
                            kind="parent",
                        )
                    )
                    seen_relationships.add(edge)

    return GedcomDocument(
        individuals=individuals,
        families=families,
        sources=sources,
        relationships=relationships,
        version=version,
    )


def load_gedcom(path: str | Path) -> GedcomDocument:
    return parse_gedcom(Path(path).read_text(encoding="utf-8"))


def _clean_value(value: str) -> str:
    return " ".join(value.replace("\r", " ").replace("\n", " ").split())


def _valid_id(value: str) -> bool:
    return bool(_XREF.fullmatch(value))


def _citation_lines(citation: SourceCitation, version: str) -> list[str]:
    if citation.source_id:
        source_value = f"@{citation.source_id}@"
    elif citation.title:
        source_value = _clean_value(citation.title)
    elif citation.url:
        source_value = _clean_value(citation.url)
    else:
        # A page or note without a source identifier/title is not a citation.
        return []
    lines = [f"2 SOUR {source_value}"]
    if citation.page:
        lines.append(f"3 PAGE {_clean_value(citation.page)}")
    if citation.text:
        lines.append(f"3 DATA\n4 TEXT {_clean_value(citation.text)}")
    if citation.url:
        lines.append(f"3 NOTE URL: {_clean_value(citation.url)}")
    if citation.parish:
        lines.append(f"3 NOTE Parish: {_clean_value(citation.parish)}")
    if citation.crop_path:
        lines.append(f"3 NOTE Crop path: {_clean_value(citation.crop_path)}")
    return lines


def export_gedcom(document: GedcomDocument, *, version: str = "7.0") -> str:
    """Serialize a supported GEDCOM 5.5.1 or 7.0 document deterministically."""
    if version not in {"5.5.1", "7.0"}:
        raise ValueError("version must be '5.5.1' or '7.0'")
    if any(not _valid_id(person.individual_id) for person in document.individuals):
        raise ValueError("GEDCOM individual IDs must contain only letters, digits, or _")
    if any(not _valid_id(source.source_id) for source in document.sources):
        raise ValueError("GEDCOM source IDs must contain only letters, digits, or _")
    if any(not _valid_id(family.family_id) for family in document.families):
        raise ValueError("GEDCOM family IDs must contain only letters, digits, or _")
    person_ids = {person.individual_id for person in document.individuals}
    if len(person_ids) != len(document.individuals):
        raise ValueError("GEDCOM individual IDs must be unique")
    source_ids = {source.source_id for source in document.sources}
    if len(source_ids) != len(document.sources):
        raise ValueError("GEDCOM source IDs must be unique")
    family_ids = {family.family_id for family in document.families}
    if len(family_ids) != len(document.families):
        raise ValueError("GEDCOM family IDs must be unique")
    all_xrefs = [*person_ids, *source_ids, *family_ids]
    if len(set(all_xrefs)) != len(all_xrefs):
        raise ValueError("GEDCOM record IDs must be unique across record types")
    for family in document.families:
        referenced_ids = {
            person_id
            for person_id in (family.husband_id, family.wife_id, *family.child_ids)
            if person_id is not None
        }
        if not referenced_ids <= person_ids:
            raise ValueError("GEDCOM family references an unknown individual")

    covered_relationships: set[tuple[str, str, str]] = set()
    for family in document.families:
        if family.husband_id and family.wife_id:
            lower_id, higher_id = sorted((family.husband_id, family.wife_id))
            covered_relationships.add((lower_id, higher_id, "spouse"))
        for parent_id in (family.husband_id, family.wife_id):
            if parent_id:
                covered_relationships.update(
                    (parent_id, child_id, "parent") for child_id in family.child_ids
                )
    for relationship in document.relationships:
        if relationship.kind == "spouse":
            lower_id, higher_id = sorted(
                (relationship.person_id, relationship.related_person_id)
            )
            key = (lower_id, higher_id, "spouse")
        else:
            key = (
                relationship.person_id,
                relationship.related_person_id,
                "parent",
            )
        if key not in covered_relationships:
            raise ValueError(
                "Relationships require explicit GEDCOM family roles; "
                "exporting them would invent HUSB/WIFE assignments"
            )

    lines = [
        "0 HEAD",
        "1 SOUR matricula-pipeline",
        "1 GEDC",
        f"2 VERS {version}",
        "2 FORM LINEAGE-LINKED",
        "1 CHAR UTF-8",
    ]
    for person in document.individuals:
        lines.extend((f"0 @{person.individual_id}@ INDI",))
        if person.name:
            if person.surname:
                lines.append(
                    f"1 NAME {_clean_value(person.name)} /{_clean_value(person.surname)}/"
                )
            else:
                lines.append(f"1 NAME {_clean_value(person.name)}")
        if person.sex:
            lines.append(f"1 SEX {_clean_value(person.sex)}")
        for event, event_name, event_date, place in (
            ("BIRT", "birth", person.birth_date, person.birth_place),
            ("DEAT", "death", person.death_date, person.death_place),
            ("EVEN", "marriage", person.marriage_date, person.marriage_place),
        ):
            event_citations = [
                citation
                for citation in person.source_citations
                if citation.event == event_name
            ]
            if event_date or place or event_citations:
                lines.append(f"1 {event}")
                if event == "EVEN":
                    lines.append("2 TYPE marriage")
                if event_date:
                    lines.append(f"2 DATE {_clean_value(event_date)}")
                if place:
                    lines.append(f"2 PLAC {_clean_value(place)}")
                for citation in event_citations:
                    lines.extend(_citation_lines(citation, version))
        for citation in person.source_citations:
            if citation.event is None:
                lines.extend(_citation_lines(citation, version))

    for family in document.families:
        lines.append(f"0 @{family.family_id}@ FAM")
        if family.husband_id:
            lines.append(f"1 HUSB @{family.husband_id}@")
        if family.wife_id:
            lines.append(f"1 WIFE @{family.wife_id}@")
        for child_id in family.child_ids:
            lines.append(f"1 CHIL @{child_id}@")

    for source in document.sources:
        lines.append(f"0 @{source.source_id}@ SOUR")
        if source.title:
            lines.append(f"1 TITL {_clean_value(source.title)}")
        if source.author:
            lines.append(f"1 AUTH {_clean_value(source.author)}")
        if source.publication:
            lines.append(f"1 PUBL {_clean_value(source.publication)}")
        if source.url:
            if version == "7.0":
                lines.append(f"1 WWW {_clean_value(source.url)}")
            else:
                lines.append(f"1 NOTE URL: {_clean_value(source.url)}")
        lines.extend(f"1 NOTE {_clean_value(note)}" for note in source.notes)

    lines.extend(("0 TRLR", ""))
    return "\n".join(lines)
