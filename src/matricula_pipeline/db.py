"""SQLite persistence with tree-scoped person identities."""

import json
import sqlite3
import unicodedata
from collections.abc import Generator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import cast

from .dates import DateData, GenealogicalDate, PartialDate
from .models import (
    EventData,
    EventType,
    ExtraField,
    Person,
    PersonData,
    PersonEvent,
    Tree,
)
from .tree_style import validate_style


class TreeNameError(ValueError):
    """A proposed tree name is empty or already used."""


def _tree_name_key(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


_SCHEMA = """
CREATE TABLE IF NOT EXISTS trees (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0)
);
CREATE TABLE IF NOT EXISTS deleted_trees (id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS people (
    tree_id INTEGER NOT NULL REFERENCES trees(id),
    id INTEGER NOT NULL,
    given_name TEXT NOT NULL,
    surname TEXT NOT NULL,
    description TEXT NOT NULL,
    PRIMARY KEY (tree_id, id),
    CHECK (length(trim(given_name)) > 0 OR length(trim(surname)) > 0)
);
CREATE TABLE IF NOT EXISTS person_standard (
 tree_id INTEGER NOT NULL, person_id INTEGER NOT NULL, sex TEXT,
 occupation TEXT NOT NULL, residence TEXT NOT NULL,
 PRIMARY KEY(tree_id, person_id),
 FOREIGN KEY(tree_id, person_id) REFERENCES people(tree_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS person_details (
    tree_id INTEGER NOT NULL,
    person_id INTEGER NOT NULL,
    preferred_name TEXT NOT NULL,
    name_variants_json TEXT NOT NULL,
    extra_json TEXT NOT NULL,
    PRIMARY KEY (tree_id, person_id),
    FOREIGN KEY (tree_id, person_id) REFERENCES people(tree_id, id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS person_events (
    tree_id INTEGER NOT NULL,
    id INTEGER NOT NULL,
    person_id INTEGER NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('birth', 'death')),
    date_json TEXT,
    place TEXT NOT NULL,
    description TEXT NOT NULL,
    extra_json TEXT NOT NULL,
    PRIMARY KEY (tree_id, id),
    FOREIGN KEY (tree_id, person_id) REFERENCES people(tree_id, id) ON DELETE CASCADE
);
"""

_TREE_SELECT = """
SELECT trees.id, trees.name, trees.icon, trees.color, COUNT(people.id) AS person_count
FROM trees LEFT JOIN people ON people.tree_id = trees.id
"""

PERSON_SELECT = """
SELECT people.*, COALESCE(standard.sex, '') AS sex,
       COALESCE(standard.occupation, '') AS occupation,
       COALESCE(standard.residence, '') AS residence,
       COALESCE(details.preferred_name, '') AS preferred_name,
       COALESCE(details.name_variants_json, '[]') AS name_variants_json,
       COALESCE(details.extra_json, '[]') AS extra_json
FROM people LEFT JOIN person_details AS details
ON details.tree_id = people.tree_id AND details.person_id = people.id
LEFT JOIN person_standard AS standard
ON standard.tree_id = people.tree_id AND standard.person_id = people.id
"""


def _extra_fields(value: str) -> tuple[ExtraField, ...]:
    items = cast(list[dict[str, str]], json.loads(value))
    return tuple(ExtraField(item["label"], item["value"]) for item in items)


def _extra_json(fields: tuple[ExtraField, ...]) -> str:
    return json.dumps(
        [{"label": field.label, "value": field.value} for field in fields],
        ensure_ascii=False,
    )


def decode_date(value: str | None) -> GenealogicalDate | None:
    if value is None:
        return None
    data = cast(DateData, json.loads(value))
    return GenealogicalDate(
        start=PartialDate(**data["start"]),
        qualifier=data["qualifier"],
        end=PartialDate(**data["end"]) if data["end"] else None,
    )


def event_from_row(row: sqlite3.Row) -> PersonEvent:
    return PersonEvent(
        tree_id=cast(int, row["tree_id"]),
        person_id=cast(int, row["person_id"]),
        id=cast(int, row["id"]),
        event_type=cast(EventType, row["event_type"]),
        date=decode_date(cast(str | None, row["date_json"])),
        place=cast(str, row["place"]),
        description=cast(str, row["description"]),
        extra_fields=_extra_fields(cast(str, row["extra_json"])),
    )


def _tree(row: sqlite3.Row) -> Tree:
    return Tree(
        id=cast(int, row["id"]),
        name=cast(str, row["name"]),
        person_count=cast(int, row["person_count"]),
        icon=cast(str, row["icon"]),
        color=cast(str, row["color"]),
    )


def person_from_row(row: sqlite3.Row) -> Person:
    return Person(
        tree_id=cast(int, row["tree_id"]),
        id=cast(int, row["id"]),
        given_name=cast(str, row["given_name"]),
        surname=cast(str, row["surname"]),
        description=cast(str, row["description"]),
        sex=cast(str, row["sex"]),
        occupation=cast(str, row["occupation"]),
        residence=cast(str, row["residence"]),
        preferred_name=cast(str, row["preferred_name"]),
        name_variants=tuple(cast(list[str], json.loads(row["name_variants_json"]))),
        extra_fields=_extra_fields(cast(str, row["extra_json"])),
    )


class Repository:
    def __init__(self, path: Path) -> None:
        self._active_connection: ContextVar[sqlite3.Connection | None] = ContextVar(
            "repository_connection", default=None
        )
        self.path: Path = path.resolve()
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(_SCHEMA)
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(trees)")
            }
            for column, default in (("icon", "tree"), ("color", "green")):
                if column not in columns:
                    connection.execute(
                        f"ALTER TABLE trees ADD COLUMN {column} "
                        f"TEXT NOT NULL DEFAULT '{default}'"
                    )
            connection.execute(
                "INSERT OR IGNORE INTO person_standard "
                "SELECT tree_id,id,NULL,'','' FROM people p WHERE NOT EXISTS "
                "(SELECT 1 FROM person_standard s "
                "WHERE s.tree_id=p.tree_id AND s.person_id=p.id)"
            )
            connection.execute(
                "INSERT OR IGNORE INTO person_details "
                "SELECT tree_id,id,'','[]','[]' FROM people p WHERE NOT EXISTS "
                "(SELECT 1 FROM person_details d "
                "WHERE d.tree_id=p.tree_id AND d.person_id=p.id)"
            )

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        active = self._active_connection.get()
        if active is not None:
            yield active
            return
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection

    @contextmanager
    def connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Share the active edit transaction with coordinated recovery operations."""
        with self._connection() as connection:
            yield connection

    @contextmanager
    def edit_transaction(self) -> Generator[sqlite3.Connection, None, None]:
        with self._connection() as connection:
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            token = self._active_connection.set(connection)
            try:
                yield connection
            finally:
                self._active_connection.reset(token)

    def list_trees(self) -> list[Tree]:
        with self._connection() as connection:
            rows = connection.execute(
                _TREE_SELECT + " GROUP BY trees.id ORDER BY trees.id DESC"
            ).fetchall()
            return [_tree(row) for row in rows]

    def get_tree(self, tree_id: int) -> Tree | None:
        with self._connection() as connection:
            row = connection.execute(
                _TREE_SELECT + " WHERE trees.id = ? GROUP BY trees.id", (tree_id,)
            ).fetchone()
            return _tree(row) if row is not None else None

    @staticmethod
    def _validate_tree_name(
        connection: sqlite3.Connection, name: str, tree_id: int | None = None
    ) -> None:
        key = _tree_name_key(name)
        if not key:
            raise TreeNameError("Vnesi ime drevesa.")
        if any(
            row["id"] != tree_id and _tree_name_key(row["name"]) == key
            for row in connection.execute("SELECT id,name FROM trees")
        ):
            raise TreeNameError("Drevo s tem imenom že obstaja. Izberi drugo ime.")

    def rename_tree(
        self, tree_id: int, name: str, icon: str | None = None, color: str | None = None
    ) -> None:
        with self._connection() as connection:
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            self._validate_tree_name(connection, name, tree_id)
            existing = connection.execute(
                "SELECT icon,color FROM trees WHERE id=?", (tree_id,)
            ).fetchone()
            if existing is None:
                raise TreeNameError("Drevesa ni mogoče najti.")
            icon = icon if icon is not None else cast(str, existing["icon"])
            color = color if color is not None else cast(str, existing["color"])
            try:
                validate_style(icon, color)
            except ValueError as error:
                raise TreeNameError(str(error)) from error
            connection.execute(
                "UPDATE trees SET name=?,icon=?,color=? WHERE id=?",
                (name.strip(), icon, color, tree_id),
            )

    def create_tree(self, name: str, icon: str = "tree", color: str = "green") -> Tree:
        name = name.strip()
        try:
            validate_style(icon, color)
        except ValueError as error:
            raise TreeNameError(str(error)) from error
        with self._connection() as connection:
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            self._validate_tree_name(connection, name)
            cursor = connection.execute(
                "INSERT INTO trees (id,name,icon,color) "
                "SELECT COALESCE(MAX(id),0)+1,?,?,? "
                "FROM (SELECT id FROM trees UNION ALL SELECT id FROM deleted_trees)",
                (name, icon, color),
            )
            return Tree(
                id=cast(int, cursor.lastrowid),
                name=name,
                person_count=0,
                icon=icon,
                color=color,
            )

    def list_people(self, tree_id: int) -> list[Person]:
        with self._connection() as connection:
            rows = connection.execute(
                PERSON_SELECT + " WHERE people.tree_id = ? ORDER BY people.id",
                (tree_id,),
            ).fetchall()
            return [person_from_row(row) for row in rows]

    def get_person(self, tree_id: int, person_id: int) -> Person | None:
        with self._connection() as connection:
            row = connection.execute(
                PERSON_SELECT + " WHERE people.tree_id = ? AND people.id = ?",
                (tree_id, person_id),
            ).fetchone()
            return person_from_row(row) if row is not None else None

    def create_person(self, tree_id: int, data: PersonData) -> int:
        with self._connection() as connection:
            return self._create_person(connection, tree_id, data)

    def _create_person(
        self, connection: sqlite3.Connection, tree_id: int, data: PersonData
    ) -> int:
        row = cast(
            sqlite3.Row,
            connection.execute(
                """
                INSERT INTO people (tree_id, id, given_name, surname, description)
                SELECT ?, COALESCE(MAX(id), 0) + 1, ?, ?, ?
                FROM people WHERE tree_id = ?
                RETURNING id
                """,
                (tree_id, data.given_name, data.surname, data.description, tree_id),
            ).fetchone(),
        )
        person_id = cast(int, row["id"])
        self._write_details(connection, tree_id, person_id, data)
        for event in data.initial_events:
            self._insert_event(connection, tree_id, person_id, event)
        return person_id

    def update_person(self, tree_id: int, person_id: int, data: PersonData) -> None:
        with self._connection() as connection:
            connection.execute(
                """UPDATE people SET given_name = ?, surname = ?, description = ?
                   WHERE tree_id = ? AND id = ?""",
                (data.given_name, data.surname, data.description, tree_id, person_id),
            )
            self._write_details(connection, tree_id, person_id, data)

    @staticmethod
    def _write_details(
        connection: sqlite3.Connection, tree_id: int, person_id: int, data: PersonData
    ) -> None:
        connection.execute(
            """INSERT INTO person_standard VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(tree_id,person_id) DO UPDATE SET sex=excluded.sex,
            occupation=excluded.occupation,residence=excluded.residence""",
            (tree_id, person_id, data.sex, data.occupation, data.residence),
        )
        connection.execute(
            """INSERT INTO person_details
               (tree_id, person_id, preferred_name, name_variants_json, extra_json)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (tree_id, person_id) DO UPDATE SET
               preferred_name = excluded.preferred_name,
               name_variants_json = excluded.name_variants_json,
               extra_json = excluded.extra_json""",
            (
                tree_id,
                person_id,
                data.preferred_name,
                json.dumps(data.name_variants, ensure_ascii=False),
                _extra_json(data.extra_fields),
            ),
        )

    def list_events(self, tree_id: int, person_id: int) -> list[PersonEvent]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM person_events "
                "WHERE tree_id = ? AND person_id = ? "
                "AND event_type IN ('birth','death') ORDER BY id",
                (tree_id, person_id),
            ).fetchall()
            return [event_from_row(row) for row in rows]

    def get_event(
        self, tree_id: int, person_id: int, event_id: int
    ) -> PersonEvent | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM person_events "
                "WHERE tree_id = ? AND person_id = ? AND id = ? "
                "AND event_type IN ('birth','death')",
                (tree_id, person_id, event_id),
            ).fetchone()
            return event_from_row(row) if row is not None else None

    def create_event(self, tree_id: int, person_id: int, data: EventData) -> int:
        with self._connection() as connection:
            return self._insert_event(connection, tree_id, person_id, data)

    @staticmethod
    def _insert_event(
        connection: sqlite3.Connection, tree_id: int, person_id: int, data: EventData
    ) -> int:
        row = cast(
            sqlite3.Row,
            connection.execute(
                """INSERT INTO person_events
               (tree_id, id, person_id, event_type, date_json,
                place, description, extra_json)
               SELECT ?, COALESCE(MAX(id), 0) + 1, ?, ?, ?, ?, ?, ?
               FROM person_events WHERE tree_id = ? RETURNING id""",
                (
                    tree_id,
                    person_id,
                    data.event_type,
                    json.dumps(data.date.to_data()) if data.date else None,
                    data.place,
                    data.description,
                    _extra_json(data.extra_fields),
                    tree_id,
                ),
            ).fetchone(),
        )
        return cast(int, row["id"])

    def update_event(
        self, tree_id: int, person_id: int, event_id: int, data: EventData
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """UPDATE person_events SET event_type = ?, date_json = ?, place = ?,
                   description = ?, extra_json = ?
                   WHERE tree_id = ? AND person_id = ? AND id = ?""",
                (
                    data.event_type,
                    json.dumps(data.date.to_data()) if data.date else None,
                    data.place,
                    data.description,
                    _extra_json(data.extra_fields),
                    tree_id,
                    person_id,
                    event_id,
                ),
            )
