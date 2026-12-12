"""Tree-owned family links, marriages, citations and conditional field writes."""

import json
import sqlite3
from dataclasses import dataclass
from typing import cast

from .dates import GenealogicalDate
from .db import Repository, decode_date
from .models import PersonData

KINDS = {
    "biological": "Biološki starš",
    "adoptive": "Posvojitelj",
    "foster": "Rejnik",
    "guardian": "Skrbnik",
}
SOURCE_KINDS = {
    "baptism": "Krstna knjiga (vir za rojstvo)",
    "marriage": "Poročna knjiga",
    "death": "Mrliška knjiga",
    "oral": "Ustno pričevanje",
    "other": "Drug vir",
}


class FamilyError(ValueError):
    """The proposed change would violate a tree's records or relationships."""


@dataclass(frozen=True)
class Marriage:
    id: int
    first_id: int | None
    second_id: int | None
    date: GenealogicalDate | None
    place: str
    description: str
    divorced: bool
    divorce_date: GenealogicalDate | None


@dataclass(frozen=True)
class Source:
    id: int
    title: str
    kind: str
    parish: str
    book: str
    page: str
    url: str
    crop_path: str
    note: str

    @property
    def incomplete(self) -> bool:
        return self.kind in {"baptism", "marriage", "death"} and not all(
            (self.parish, self.book, self.page, self.crop_path)
        )


@dataclass(frozen=True)
class Link:
    parent_id: int
    child_id: int
    kind: str


_SCHEMA = """
CREATE TABLE IF NOT EXISTS family_links (
 tree_id INTEGER NOT NULL,parent_id INTEGER NOT NULL,child_id INTEGER NOT
 NULL,kind TEXT NOT NULL,
 PRIMARY KEY(tree_id,parent_id,child_id,kind),
 FOREIGN KEY(tree_id,parent_id) REFERENCES people(tree_id,id),
 FOREIGN KEY(tree_id,child_id) REFERENCES people(tree_id,id));
CREATE TABLE IF NOT EXISTS marriages (
 tree_id INTEGER NOT NULL,id INTEGER NOT NULL,first_id INTEGER,second_id INTEGER,
 date_json TEXT,place TEXT NOT NULL,description TEXT NOT NULL,divorced INTEGER
 NOT NULL DEFAULT 0,divorce_date_json TEXT,
 PRIMARY KEY(tree_id,id),FOREIGN KEY(tree_id,first_id) REFERENCES people(tree_id,id),
 FOREIGN KEY(tree_id,second_id) REFERENCES people(tree_id,id));
CREATE TABLE IF NOT EXISTS sources (
 tree_id INTEGER NOT NULL,id INTEGER NOT NULL,title TEXT NOT NULL,kind TEXT NOT NULL,
 parish TEXT NOT NULL,book TEXT NOT NULL,page TEXT NOT NULL,url TEXT NOT
 NULL,crop_path TEXT NOT NULL,note TEXT NOT NULL,
 PRIMARY KEY(tree_id,id),FOREIGN KEY(tree_id) REFERENCES trees(id));
CREATE TABLE IF NOT EXISTS citations (
 tree_id INTEGER NOT NULL,source_id INTEGER NOT NULL,person_id INTEGER NOT NULL,
 field TEXT NOT NULL DEFAULT '',event_id INTEGER,marriage_id INTEGER,
 FOREIGN KEY(tree_id,source_id) REFERENCES sources(tree_id,id),
 FOREIGN KEY(tree_id,person_id) REFERENCES people(tree_id,id),
 FOREIGN KEY(tree_id,event_id) REFERENCES person_events(tree_id,id),
 FOREIGN KEY(tree_id,marriage_id) REFERENCES marriages(tree_id,id));
"""


class FamilyRepository(Repository):
    def initialize_family(self) -> None:
        with self._connection() as c:
            c.executescript(_SCHEMA)
            if any(
                row["name"] == "first_id" and row["notnull"]
                for row in c.execute("PRAGMA table_info(marriages)")
            ):
                c.execute("PRAGMA foreign_keys=OFF")
                c.execute(
                    "CREATE TABLE marriages_new (tree_id INTEGER NOT NULL, "
                    "id INTEGER NOT NULL, first_id INTEGER, second_id INTEGER, "
                    "date_json TEXT, place TEXT NOT NULL, description TEXT NOT NULL, "
                    "divorced INTEGER NOT NULL DEFAULT 0, divorce_date_json TEXT, "
                    "PRIMARY KEY(tree_id,id), FOREIGN KEY(tree_id,first_id) "
                    "REFERENCES people(tree_id,id), FOREIGN KEY(tree_id,second_id) "
                    "REFERENCES people(tree_id,id))"
                )
                c.execute("INSERT INTO marriages_new SELECT * FROM marriages")
                c.execute("DROP TABLE marriages")
                c.execute("ALTER TABLE marriages_new RENAME TO marriages")

    def chronology_warnings(self, tree_id: int) -> list[str]:
        people = self.list_people(tree_id)
        names = {p.id: p.display_name for p in people}
        births = {
            p.id: next(
                (
                    e.date
                    for e in self.list_events(tree_id, p.id)
                    if e.event_type == "birth"
                    and e.date
                    and e.date.qualifier in {"exact", "range"}
                ),
                None,
            )
            for p in people
        }
        warnings: list[str] = []
        for link in self.links(tree_id):
            parent, child = births[link.parent_id], births[link.child_id]
            if (
                link.kind in {"biological", "adoptive"}
                and parent
                and child
                and parent.start.earliest() > (child.end or child.start).latest()
            ):
                warnings.append(
                    f"Preveri datume: {names[link.parent_id]} je rojen "
                    f"po otroku {names[link.child_id]}."
                )
        return warnings

    def links(self, tree_id: int) -> list[Link]:
        with self._connection() as c:
            return [
                Link(
                    cast(int, r["parent_id"]),
                    cast(int, r["child_id"]),
                    cast(str, r["kind"]),
                )
                for r in c.execute(
                    "SELECT * FROM family_links WHERE tree_id=?", (tree_id,)
                )
            ]

    def add_link(self, tree_id: int, parent_id: int, child_id: int, kind: str) -> None:
        with self._connection() as connection:
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            self._add_link(connection, tree_id, parent_id, child_id, kind)

    @staticmethod
    def _add_link(
        c: sqlite3.Connection, tree_id: int, parent_id: int, child_id: int, kind: str
    ) -> None:
        if kind not in KINDS or parent_id == child_id:
            raise FamilyError("Izberi različni osebi in veljavno vrsto vezi.")
        count = c.execute(
            "SELECT COUNT(*) FROM people WHERE tree_id=? AND id IN (?,?)",
            (tree_id, parent_id, child_id),
        ).fetchone()[0]
        if count != 2:
            raise FamilyError("Obe osebi morata pripadati temu drevesu.")
        if kind in {"biological", "adoptive"}:
            cycle = c.execute(
                """WITH RECURSIVE descendants(id) AS (
                    SELECT child_id FROM family_links
                    WHERE tree_id=? AND parent_id=?
                    AND kind IN ('biological','adoptive')
                    UNION
                    SELECT f.child_id FROM family_links f
                    JOIN descendants d ON f.parent_id=d.id
                    WHERE f.tree_id=? AND f.kind IN ('biological','adoptive')
                ) SELECT 1 FROM descendants WHERE id=?""",
                (tree_id, child_id, tree_id, parent_id),
            ).fetchone()
            if cycle:
                raise FamilyError("Ta povezava bi ustvarila krog prednikov.")
        exists = c.execute(
            "SELECT 1 FROM family_links WHERE tree_id=? AND parent_id=? AND "
            "child_id=? AND kind=?",
            (tree_id, parent_id, child_id, kind),
        ).fetchone()
        if exists:
            raise FamilyError("Ta vez je že vnesena.")
        c.execute(
            "INSERT INTO family_links VALUES (?,?,?,?)",
            (tree_id, parent_id, child_id, kind),
        )

    def relative_defaults(
        self,
        tree_id: int,
        focus: int,
        relation: str,
        sex: str,
        birth: GenealogicalDate | None,
        other_parent: int | None,
    ) -> dict[str, object]:
        person = self.get_person(tree_id, focus)
        if person is None:
            raise FamilyError("Osebe ni mogoče najti.")
        people = {p.id: p for p in self.list_people(tree_id)}
        if other_parent is not None and other_parent not in people:
            raise FamilyError("Drugi starš ne pripada temu drevesu.")
        candidates: set[int] = set()
        if relation == "child" and birth and birth.qualifier in {"exact", "range"}:
            first_birth = birth.start.earliest()
            last_birth = (birth.end or birth.start).latest()
            for marriage in self.marriages(tree_id):
                if focus not in (marriage.first_id, marriage.second_id):
                    continue
                spouse = (
                    marriage.second_id
                    if marriage.first_id == focus
                    else marriage.first_id
                )
                if (
                    spouse is None
                    or people[spouse].sex == person.sex
                    or not marriage.date
                ):
                    continue
                if marriage.date.qualifier not in {"exact", "range"}:
                    continue
                wedding = (marriage.date.end or marriage.date.start).latest()
                if first_birth < wedding:
                    continue
                deaths = [
                    e.date
                    for parent in (focus, spouse)
                    for e in self.list_events(tree_id, parent)
                    if e.event_type == "death" and e.date
                ]
                if any(d.qualifier not in {"exact", "range"} for d in deaths):
                    continue
                if deaths and last_birth > min(d.start.earliest() for d in deaths):
                    continue
                if marriage.divorced and marriage.divorce_date:
                    if marriage.divorce_date.qualifier not in {"exact", "range"}:
                        continue
                    if last_birth > marriage.divorce_date.start.earliest():
                        continue
                candidates.add(spouse)
        suggested = next(iter(candidates)) if len(candidates) == 1 else None
        father = (
            person
            if person.sex == "male"
            else people.get(
                other_parent if other_parent is not None else suggested or 0
            )
        )
        surname = ""
        if relation == "parent" and sex == "male":
            surname = person.surname
        elif relation == "child" and father and father.sex == "male":
            surname = father.surname
        return {"other_parent": suggested, "surname": surname}

    def create_relative(
        self,
        tree_id: int,
        focus: int,
        relation: str,
        data: PersonData | None,
        other_parent: int | None,
        existing: int | None,
        when: GenealogicalDate | None,
        place: str,
        description: str,
        kind: str = "biological",
    ) -> int:
        if relation not in {"parent", "child", "spouse"} or kind not in KINDS:
            raise FamilyError("Izberi veljavno sorodstveno vez.")
        with self._connection() as connection:
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            for person_id in (focus, other_parent, existing):
                if (
                    person_id is not None
                    and connection.execute(
                        "SELECT 1 FROM people WHERE tree_id=? AND id=?",
                        (tree_id, person_id),
                    ).fetchone()
                    is None
                ):
                    raise FamilyError("Izbrana oseba ne pripada temu drevesu.")
            if other_parent == focus or existing == focus:
                raise FamilyError("Izberi drugo osebo.")
            if existing is None:
                if data is None:
                    raise FamilyError("Vnesi podatke nove osebe.")
                relative = self._create_person(connection, tree_id, data)
            else:
                relative = existing
            if relation == "spouse":
                marriage_id = connection.execute(
                    "SELECT COALESCE(MAX(id),0)+1 FROM marriages WHERE tree_id=?",
                    (tree_id,),
                ).fetchone()[0]
                connection.execute(
                    "INSERT INTO marriages VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        tree_id,
                        marriage_id,
                        focus,
                        relative,
                        json.dumps(when.to_data()) if when else None,
                        place,
                        description,
                        0,
                        None,
                    ),
                )
            else:
                parent, child = (
                    (relative, focus) if relation == "parent" else (focus, relative)
                )
                self._add_link(connection, tree_id, parent, child, kind)
                if relation == "child" and other_parent is not None:
                    self._add_link(connection, tree_id, other_parent, child, kind)
            return relative

    def marriages(self, tree_id: int) -> list[Marriage]:
        with self._connection() as c:
            return [
                Marriage(
                    cast(int, r["id"]),
                    cast(int | None, r["first_id"]),
                    cast(int | None, r["second_id"]),
                    decode_date(r["date_json"]),
                    cast(str, r["place"]),
                    cast(str, r["description"]),
                    bool(r["divorced"]),
                    decode_date(r["divorce_date_json"]),
                )
                for r in c.execute(
                    "SELECT * FROM marriages WHERE tree_id=? ORDER BY id", (tree_id,)
                )
            ]

    def save_marriage(
        self,
        tree_id: int,
        first: int,
        second: int,
        when: GenealogicalDate | None,
        place: str,
        description: str,
        divorced: bool,
        divorce_date: GenealogicalDate | None,
    ) -> int:
        if first == second:
            raise FamilyError("Za zakon izberi različni osebi.")
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            if (
                c.execute(
                    "SELECT COUNT(*) FROM people WHERE tree_id=? AND id IN (?,?)",
                    (tree_id, first, second),
                ).fetchone()[0]
                != 2
            ):
                raise FamilyError("Partnerja morata pripadati temu drevesu.")
            values = (
                first,
                second,
                json.dumps(when.to_data()) if when else None,
                place,
                description,
                int(divorced),
                json.dumps(divorce_date.to_data()) if divorce_date else None,
            )
            marriage_id = cast(
                int,
                c.execute(
                    "SELECT COALESCE(MAX(id),0)+1 FROM marriages WHERE tree_id=?",
                    (tree_id,),
                ).fetchone()[0],
            )
            c.execute(
                "INSERT INTO marriages VALUES (?,?,?,?,?,?,?,?,?)",
                (tree_id, marriage_id, *values),
            )
            return marriage_id

    def sources(self, tree_id: int, person_id: int | None = None) -> list[Source]:
        with self._connection() as c:
            query = "SELECT DISTINCT s.* FROM sources s"
            args: tuple[int, ...] = (tree_id,)
            if person_id is not None:
                query += " JOIN citations x ON x.tree_id=s.tree_id AND x.source_id=s.id"
            query += " WHERE s.tree_id=?"
            if person_id is not None:
                query += " AND x.person_id=?"
                args = (tree_id, person_id)
            return [
                Source(
                    cast(int, r["id"]),
                    *(
                        cast(str, r[k])
                        for k in (
                            "title",
                            "kind",
                            "parish",
                            "book",
                            "page",
                            "url",
                            "crop_path",
                            "note",
                        )
                    ),
                )
                for r in c.execute(query + " ORDER BY s.id", args)
            ]

    def save_source(
        self,
        tree_id: int,
        fields: dict[str, str],
        people: list[int],
        field: str = "",
        event_id: int | None = None,
        marriage_id: int | None = None,
        source_id: int | None = None,
    ) -> int:
        if source_id is None and (
            not fields["title"].strip() or fields["kind"] not in SOURCE_KINDS
        ):
            raise FamilyError("Vnesi naslov in vrsto vira.")
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            for person_id in people:
                if (
                    c.execute(
                        "SELECT 1 FROM people WHERE tree_id=? AND id=?",
                        (tree_id, person_id),
                    ).fetchone()
                    is None
                ):
                    raise FamilyError("Povezana oseba ne pripada temu drevesu.")
            if event_id is not None:
                row = c.execute(
                    "SELECT person_id FROM person_events WHERE tree_id=? AND id=?",
                    (tree_id, event_id),
                ).fetchone()
                if row is None or row[0] not in people:
                    raise FamilyError("Dogodek ne pripada izbrani osebi.")
            if (
                marriage_id is not None
                and c.execute(
                    "SELECT 1 FROM marriages WHERE tree_id=? AND id=?",
                    (tree_id, marriage_id),
                ).fetchone()
                is None
            ):
                raise FamilyError("Zakon ne pripada temu drevesu.")
            if source_id is None:
                source_id = cast(
                    int,
                    c.execute(
                        "SELECT COALESCE(MAX(id),0)+1 FROM sources WHERE tree_id=?",
                        (tree_id,),
                    ).fetchone()[0],
                )
                c.execute(
                    "INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        tree_id,
                        source_id,
                        *(
                            fields[k]
                            for k in (
                                "title",
                                "kind",
                                "parish",
                                "book",
                                "page",
                                "url",
                                "crop_path",
                                "note",
                            )
                        ),
                    ),
                )
            elif (
                c.execute(
                    "SELECT 1 FROM sources WHERE tree_id=? AND id=?",
                    (tree_id, source_id),
                ).fetchone()
                is None
            ):
                raise FamilyError("Vir ne pripada temu drevesu.")
            for person_id in dict.fromkeys(people):
                c.execute(
                    "INSERT INTO citations VALUES (?,?,?,?,?,?)",
                    (tree_id, source_id, person_id, field, event_id, marriage_id),
                )
            return source_id

    def citations(self, tree_id: int) -> list[dict[str, object]]:
        with self._connection() as connection:
            return [
                {
                    key: cast(object, row[key])
                    for key in (
                        "source_id",
                        "person_id",
                        "field",
                        "event_id",
                        "marriage_id",
                    )
                }
                for row in connection.execute(
                    "SELECT * FROM citations WHERE tree_id=?", (tree_id,)
                )
            ]

    def patch_field(
        self,
        tree_id: int,
        entity: str,
        record_id: int,
        person_id: int | None,
        field: str,
        expected: object,
        value: object,
    ) -> tuple[bool, object]:
        base = {"given_name", "surname", "description"}
        standard = {"sex", "occupation", "residence"}
        details = {"preferred_name", "name_variants", "extra_fields"}
        allowed = {
            "person": base | standard | details,
            "event": {"event_type", "date", "place", "description", "extra_fields"},
            "source": {
                "title",
                "kind",
                "parish",
                "book",
                "page",
                "url",
                "crop_path",
                "note",
            },
            "marriage": {"place", "description", "date", "divorced", "divorce_date"},
        }
        if field not in allowed.get(entity, set()):
            raise FamilyError("Tega polja ni mogoče spreminjati.")
        table = {
            "event": "person_events",
            "source": "sources",
            "marriage": "marriages",
        }.get(
            entity,
            "people"
            if field in base
            else "person_standard"
            if field in standard
            else "person_details",
        )
        column = {
            "date": "date_json",
            "divorce_date": "divorce_date_json",
            "extra_fields": "extra_json",
            "name_variants": "name_variants_json",
        }.get(field, field)
        id_column = (
            "person_id" if table in {"person_standard", "person_details"} else "id"
        )
        where = f"tree_id=? AND {id_column}=?"
        args: tuple[int, ...] = (tree_id, record_id)
        if entity == "event":
            where += " AND person_id=?"
            args += (cast(int, person_id),)
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                f"SELECT {column} FROM {table} WHERE {where}", args
            ).fetchone()
            if row is None:
                raise FamilyError("Zapisa ni mogoče najti.")
            raw = cast(object, row[0])
            current = (
                json.loads(cast(str, raw))
                if column.endswith("_json") and raw is not None
                else bool(raw)
                if field == "divorced"
                else raw
            )
            if current != expected:
                return False, current
            if column.endswith("_json"):
                if field in {"date", "divorce_date"}:
                    if value is not None:
                        if not isinstance(value, dict):
                            raise FamilyError("Neveljaven datum.")
                        date_value = cast(dict[str, object], value)
                        if date_value.get("qualifier") not in {
                            "exact",
                            "about",
                            "before",
                            "after",
                            "range",
                        }:
                            raise FamilyError("Neveljaven datum.")
                        for part in ("start", "end"):
                            raw_part = date_value.get(part)
                            if raw_part is None and part == "end":
                                continue
                            if not isinstance(raw_part, dict):
                                raise FamilyError("Vnesi leto datuma.")
                            item = cast(dict[str, object], raw_part)
                            year = item.get("year")
                            if not isinstance(year, int) or isinstance(year, bool):
                                raise FamilyError("Vnesi leto datuma.")
                            for key in ("month", "day"):
                                component = item.get(key)
                                if component is not None and (
                                    not isinstance(component, int)
                                    or isinstance(component, bool)
                                ):
                                    raise FamilyError("Neveljaven mesec ali dan.")
                        decode_date(json.dumps(value))
                elif field == "name_variants":
                    if not isinstance(value, list) or not all(
                        isinstance(x, str) for x in cast(list[object], value)
                    ):
                        raise FamilyError("Različice imen morajo biti seznam imen.")
                else:
                    if not isinstance(value, list):
                        raise FamilyError("Dodatni podatki potrebujejo seznam.")
                    for raw_item in cast(list[object], value):
                        if not isinstance(raw_item, dict):
                            raise FamilyError(
                                "Dodatni podatek potrebuje naziv in vrednost."
                            )
                        extra = cast(dict[str, object], raw_item)
                        label, content = extra.get("label"), extra.get("value")
                        if not isinstance(label, str) or not isinstance(content, str):
                            raise FamilyError(
                                "Dodatni podatek potrebuje naziv in vrednost."
                            )
                        if not label.strip() or not content.strip():
                            raise FamilyError(
                                "Dodatni podatek potrebuje naziv in vrednost."
                            )
                stored = (
                    json.dumps(value, ensure_ascii=False) if value is not None else None
                )
            elif field == "divorced":
                if not isinstance(value, bool):
                    raise FamilyError("Neveljavna vrednost ločitve.")
                stored = int(value)
            else:
                if not isinstance(value, str):
                    raise FamilyError("Vnesi besedilno vrednost.")
                value = value.strip()
                if field == "sex" and value not in {"male", "female"}:
                    raise FamilyError("Izberi moški ali ženski.")
                if field == "event_type" and value not in {"birth", "death"}:
                    raise FamilyError("Izberi rojstvo ali smrt.")
                if field == "kind" and value not in SOURCE_KINDS:
                    raise FamilyError("Izberi vrsto vira.")
                if field == "title" and not value:
                    raise FamilyError("Vnesi naslov vira.")
                if field in {"given_name", "surname"} and not value:
                    other = "surname" if field == "given_name" else "given_name"
                    if not c.execute(
                        f"SELECT {other} FROM people WHERE tree_id=? AND id=?",
                        (tree_id, record_id),
                    ).fetchone()[0]:
                        raise FamilyError("Vnesi vsaj ime ali priimek.")
                stored = value
            c.execute(f"UPDATE {table} SET {column}=? WHERE {where}", (stored, *args))
            return True, cast(object, value)

    def save_event_conditional(
        self,
        tree_id: int,
        person_id: int,
        event_id: int,
        data: object,
        expected: dict[str, object],
    ) -> tuple[bool, dict[str, object], dict[str, object]]:
        from .db import event_from_row

        proposed = event_values(data)
        if set(expected) != set(proposed):
            raise FamilyError("Ponovno odpri obrazec dogodka.")
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                "SELECT * FROM person_events WHERE tree_id=? AND person_id=? AND id=?",
                (tree_id, person_id, event_id),
            ).fetchone()
            if row is None:
                raise FamilyError("Dogodek ne obstaja.")
            current = event_values(event_from_row(row))
            changed = {k: v for k, v in proposed.items() if v != expected[k]}
            merged = {**current, **changed}
            if any(current[k] != expected[k] for k in changed):
                return False, merged, current
            c.execute(
                "UPDATE person_events SET "
                "event_type=?,date_json=?,place=?,description=?,extra_json=? WHERE "
                "tree_id=? AND person_id=? AND id=?",
                (
                    merged["event_type"],
                    json.dumps(merged["date"]) if merged["date"] else None,
                    merged["place"],
                    merged["description"],
                    json.dumps(merged["extra_fields"], ensure_ascii=False),
                    tree_id,
                    person_id,
                    event_id,
                ),
            )
            return True, merged, current

    def person_snapshot(self, tree_id: int, person_id: int) -> dict[str, object]:
        person = self.get_person(tree_id, person_id)
        if person is None:
            raise FamilyError("Oseba ne obstaja.")
        return person_values(person)

    def save_profile(
        self, tree_id: int, person_id: int, data: object, expected: dict[str, object]
    ) -> tuple[bool, dict[str, object], dict[str, object]]:
        from .db import PERSON_SELECT, person_from_row
        from .models import PersonData

        if not isinstance(data, PersonData):
            raise FamilyError("Neveljaven osebni zapis.")
        proposed = person_values(data)
        if set(expected) != set(proposed):
            raise FamilyError("Ponovno odpri obrazec za urejanje.")
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                PERSON_SELECT + " WHERE people.tree_id=? AND people.id=?",
                (tree_id, person_id),
            ).fetchone()
            if row is None:
                raise FamilyError("Oseba ne obstaja.")
            current = person_values(person_from_row(row))
            changed = {k: v for k, v in proposed.items() if v != expected[k]}
            merged = {**current, **changed}
            conflicts = {k: current[k] for k in changed if current[k] != expected[k]}
            if conflicts:
                return False, merged, current
            if not (merged["given_name"] or merged["surname"]):
                raise FamilyError("Vnesi vsaj ime ali priimek.")
            c.execute(
                "UPDATE people SET given_name=?,surname=?,description=? WHERE "
                "tree_id=? AND id=?",
                (
                    merged["given_name"],
                    merged["surname"],
                    merged["description"],
                    tree_id,
                    person_id,
                ),
            )
            self._write_details(c, tree_id, person_id, person_from_values(merged))
            return True, merged, current


def person_values(person: object) -> dict[str, object]:
    from .models import PersonData

    if not isinstance(person, PersonData):
        raise FamilyError("Neveljavna oseba.")
    return {
        **{
            k: getattr(person, k)
            for k in (
                "given_name",
                "surname",
                "description",
                "preferred_name",
                "sex",
                "occupation",
                "residence",
            )
        },
        "name_variants": list(person.name_variants),
        "extra_fields": [
            {"label": x.label, "value": x.value} for x in person.extra_fields
        ],
    }


def person_from_values(data: dict[str, object]):
    from .models import ExtraField, PersonData

    return PersonData(
        given_name=cast(str, data["given_name"]),
        surname=cast(str, data["surname"]),
        description=cast(str, data["description"]),
        preferred_name=cast(str, data["preferred_name"]),
        sex=cast(str, data["sex"]),
        occupation=cast(str, data["occupation"]),
        residence=cast(str, data["residence"]),
        name_variants=tuple(cast(list[str], data["name_variants"])),
        extra_fields=tuple(
            ExtraField(x["label"], x["value"])
            for x in cast(list[dict[str, str]], data["extra_fields"])
        ),
    )


def event_values(event: object) -> dict[str, object]:
    from .models import EventData

    if not isinstance(event, EventData):
        raise FamilyError("Neveljaven dogodek.")
    return {
        "event_type": event.event_type,
        "date": event.date.to_data() if event.date else None,
        "place": event.place,
        "description": event.description,
        "extra_fields": [
            {"label": x.label, "value": x.value} for x in event.extra_fields
        ],
    }
