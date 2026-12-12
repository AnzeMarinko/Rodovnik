"""Scoped row changes, deletion effects and client-owned undo data."""

import json
import sqlite3
from typing import Any, cast

from .db import decode_date
from .media import MediaRepository
from .normalization import MediaError

Row = dict[str, Any]
State = dict[str, list[Row]]
TABLES = {
    "people": ("id",),
    "person_standard": ("person_id",),
    "person_details": ("person_id",),
    "person_events": ("id",),
    "marriages": ("id",),
    "family_links": ("parent_id", "child_id", "kind"),
    "sources": ("id",),
    "citations": ("source_id", "person_id", "field", "event_id", "marriage_id"),
    "media_items": ("id",),
    "media_links": ("media_id", "kind", "target_id"),
    "profile_photos": ("person_id",),
}


def snapshot(c: sqlite3.Connection, tree_id: int) -> State:
    return {
        table: [
            dict(row)
            for row in c.execute(f"SELECT * FROM {table} WHERE tree_id=?", (tree_id,))
        ]
        for table in TABLES
    }


def row_key(table: str, row: Row) -> str:
    return json.dumps([row[column] for column in TABLES[table]], sort_keys=True)


def change_context(table: str, row: Row, records: State) -> Row:
    people = {person["id"]: person for person in records["people"]}

    def name(person_id: object) -> str:
        person = people.get(person_id)
        if person is None:
            return ""
        details = next(
            (
                item
                for item in reversed(records["person_details"])
                if item["person_id"] == person_id
            ),
            cast(Row, {}),
        )
        return details.get("preferred_name") or " ".join(
            part for part in (person["given_name"], person["surname"]) if part
        )

    context: Row = {}
    person_id = row.get("id") if table == "people" else row.get("person_id")
    if table == "media_links" and row.get("kind") == "person":
        person_id = row.get("target_id")
    if person_id is not None:
        context.update(person_id=person_id, person_name=name(person_id))
    if table == "person_events":
        event_date = decode_date(row["date_json"])
        context.update(
            event_id=row["id"],
            event_label={"birth": "Rojstvo", "death": "Smrt"}.get(
                row["event_type"], "Dogodek"
            ),
            event_date=event_date.display if event_date else "",
        )
    elif row.get("event_id") is not None:
        event = next(
            (
                event
                for event in records["person_events"]
                if event["id"] == row["event_id"]
            ),
            None,
        )
        if event:
            context.update(
                event_id=event["id"],
                event_label={"birth": "Rojstvo", "death": "Smrt"}.get(
                    event["event_type"], "Dogodek"
                ),
            )
    if table == "family_links":
        context["record_label"] = " → ".join(
            filter(None, (name(row["parent_id"]), name(row["child_id"])))
        )
    elif table == "marriages":
        context["record_label"] = "Zakon: " + " in ".join(
            filter(None, (name(row["first_id"]), name(row["second_id"])))
        )
    elif table in {"sources", "media_items"}:
        context["record_label"] = row.get("title", "")
        if table == "sources":
            person_ids = {
                item["person_id"]
                for item in records["citations"]
                if item["source_id"] == row["id"]
            }
        else:
            person_ids = {
                item["target_id"]
                for item in records["media_links"]
                if item["kind"] == "person" and item["media_id"] == row["id"]
            }
        context["person_name"] = ", ".join(
            filter(None, (name(pid) for pid in sorted(person_ids)))
        )
    event_heading = context.get("event_label", "")
    if event_heading and context.get("event_date"):
        event_heading += " (" + context["event_date"] + ")"
    context["label"] = " · ".join(
        filter(
            None,
            (
                context.get("person_name"),
                event_heading,
                context.get("record_label"),
            ),
        )
    )
    return context


def comparable(column: str, value: object) -> object:
    if column.endswith("_json") and isinstance(value, str):
        return json.dumps(json.loads(value), sort_keys=True, ensure_ascii=False)
    return value


def changes(before: State, after: State, generation: str) -> Row:
    result: list[Row] = []
    records = {table: [*before[table], *after[table]] for table in TABLES}
    for table in TABLES:
        left = {row_key(table, row): row for row in before[table]}
        right = {row_key(table, row): row for row in after[table]}
        for key in left.keys() | right.keys():
            a, b = left.get(key), right.get(key)
            if a == b:
                continue
            columns = [
                k
                for k in (a or b or {})
                if k not in {"tree_id", "version"}
                and (
                    a is None or b is None or comparable(k, a[k]) != comparable(k, b[k])
                )
            ]
            if not columns:
                continue
            result.append(
                {
                    "table": table,
                    "key": json.loads(key),
                    "columns": columns,
                    "before": a,
                    "after": b,
                    "context": change_context(table, b or a or {}, records),
                }
            )
    return {"generation": generation, "rows": result}


def scoped_current(
    c: sqlite3.Connection, tree_id: int, change: Row
) -> list[Row | None]:
    current: list[Row | None] = []
    raw_rows: object = change.get("rows")
    if not isinstance(raw_rows, list):
        raise MediaError("Neveljaven korak razveljavitve.")
    for raw_item in cast(list[object], raw_rows):
        if not isinstance(raw_item, dict):
            raise MediaError("Neveljaven korak razveljavitve.")
        item = cast(Row, raw_item)
        if not {"table", "key", "columns", "before", "after"} <= item.keys():
            raise MediaError("Neveljaven korak razveljavitve.")
        table = item["table"]
        if table not in TABLES or len(item["key"]) != len(TABLES[table]):
            raise MediaError("Neveljaven korak razveljavitve.")
        where = " AND ".join(f"{key} IS ?" for key in TABLES[table])
        row = c.execute(
            f"SELECT * FROM {table} WHERE tree_id=? AND {where}",
            (tree_id, *item["key"]),
        ).fetchone()
        current.append(dict(row) if row else None)
    return current


def projected(rows: list[Row | None], change: Row) -> list[Row | None]:
    return [
        None
        if row is None
        else {key: comparable(key, row.get(key)) for key in item["columns"]}
        for row, item in zip(rows, change["rows"], strict=True)
    ]


def validate_date(value: str | None) -> None:
    if value is None:
        return
    data = json.loads(value)
    if not isinstance(data, dict) or cast(Row, data).get("qualifier") not in {
        "exact",
        "about",
        "before",
        "after",
        "range",
    }:
        raise MediaError("Neveljaven datum v podatkih.")
    decode_date(value)


def validate_state(
    c: sqlite3.Connection,
    tree_id: int,
    repository: MediaRepository,
    required_files: set[str] | None = None,
) -> None:
    for table in TABLES:
        schema = list(c.execute(f"PRAGMA table_info({table})"))
        for row in c.execute(f"SELECT * FROM {table} WHERE tree_id=?", (tree_id,)):
            for column in schema:
                value = row[column["name"]]
                if (
                    value is not None
                    and column["type"] == "INTEGER"
                    and not isinstance(value, int)
                ):
                    raise MediaError("Neveljaven celoštevilski podatek.")
                if (
                    value is not None
                    and column["type"] == "TEXT"
                    and not isinstance(value, str)
                ):
                    raise MediaError("Neveljaven besedilni podatek.")
            for key in ("extra_json", "name_variants_json"):
                if key not in set(row.keys()):
                    continue
                values = json.loads(row[key])
                if not isinstance(values, list):
                    raise MediaError("Neveljavni dodatni podatki ali različice imen.")
                for item in cast(list[object], values):
                    if key == "name_variants_json":
                        if not isinstance(item, str):
                            raise MediaError("Različice imen morajo biti besedilo.")
                    elif (
                        not isinstance(item, dict)
                        or set(cast(Row, item)) != {"label", "value"}
                        or not all(
                            isinstance(v, str) and v.strip()
                            for v in cast(Row, item).values()
                        )
                    ):
                        raise MediaError("Dodatni podatek potrebuje naziv in vrednost.")
    missing_profile = c.execute(
        "SELECT 1 FROM people p LEFT JOIN person_standard s "
        "ON s.tree_id=p.tree_id AND s.person_id=p.id "
        "LEFT JOIN person_details d ON d.tree_id=p.tree_id AND d.person_id=p.id "
        "WHERE p.tree_id=? AND (s.person_id IS NULL OR d.person_id IS NULL) LIMIT 1",
        (tree_id,),
    ).fetchone()
    if missing_profile:
        raise MediaError("Manjkajo standardni ali dodatni podatki osebe.")
    for row in c.execute("SELECT sex FROM person_standard WHERE tree_id=?", (tree_id,)):
        if row["sex"] not in {"male", "female", None, ""}:
            raise MediaError("Izberi moški ali ženski spol.")
    if c.execute("PRAGMA foreign_key_check").fetchone():
        raise MediaError("Manjka povezan zapis. Preglej in razreši konflikt.")
    for row in c.execute("SELECT * FROM person_events WHERE tree_id=?", (tree_id,)):
        if row["event_type"] not in {"birth", "death"}:
            raise MediaError("Neveljavna vrsta dogodka.")
        if row["date_json"]:
            validate_date(row["date_json"])
    for row in c.execute("SELECT * FROM marriages WHERE tree_id=?", (tree_id,)):
        if row["divorced"] not in {0, 1}:
            raise MediaError("Neveljaven podatek o ločitvi.")
        if row["first_id"] is None and row["second_id"] is None:
            raise MediaError("Zakon mora imeti vsaj enega preostalega partnerja.")
        if row["first_id"] == row["second_id"]:
            raise MediaError("Partnerja morata biti različna.")
        for key in ("date_json", "divorce_date_json"):
            if row[key]:
                validate_date(row[key])
    for row in c.execute("SELECT kind FROM sources WHERE tree_id=?", (tree_id,)):
        if row["kind"] not in {"baptism", "marriage", "death", "oral", "other"}:
            raise MediaError("Neveljavna vrsta vira.")
    for row in c.execute("SELECT * FROM family_links WHERE tree_id=?", (tree_id,)):
        if (
            row["kind"] not in {"biological", "adoptive", "foster", "guardian"}
            or row["parent_id"] == row["child_id"]
        ):
            raise MediaError("Neveljavna sorodstvena vez.")
    cycle = c.execute(
        """WITH RECURSIVE paths(a,b) AS (
        SELECT parent_id,child_id FROM family_links WHERE tree_id=?
        AND kind IN ('biological','adoptive')
        UNION SELECT p.a,f.child_id FROM paths p JOIN family_links f ON f.parent_id=p.b
        WHERE f.tree_id=? AND f.kind IN ('biological','adoptive'))
        SELECT 1 FROM paths WHERE a=b LIMIT 1""",
        (tree_id, tree_id),
    ).fetchone()
    if cycle:
        raise MediaError("Ta sprememba bi ustvarila krog prednikov.")
    for row in c.execute("SELECT * FROM media_links WHERE tree_id=?", (tree_id,)):
        if not repository.target_exists(c, tree_id, row["kind"], row["target_id"]):
            raise MediaError("Manjka oseba, zakon ali vir povezave gradiva.")
    for row in c.execute("SELECT * FROM media_items WHERE tree_id=?", (tree_id,)):
        if row["state"] not in {"active", "trash"}:
            raise MediaError("Neveljavno stanje gradiva.")
        path = repository.file_path(dict(row)).resolve()
        if not path.is_relative_to((repository.media_root / str(tree_id)).resolve()):
            raise MediaError("Datoteka ne pripada temu drevesu.")
        if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".pdf", ".mp3", ".mp4"}:
            raise MediaError("Nepodprt končni format gradiva.")
        if (
            required_files is None or row["id"] in required_files
        ) and not path.is_file():
            raise MediaError(
                "Datoteka je bila trajno odstranjena in je ni mogoče obnoviti."
            )
    for row in c.execute("SELECT * FROM profile_photos WHERE tree_id=?", (tree_id,)):
        media = c.execute(
            "SELECT * FROM media_items WHERE tree_id=? AND id=?",
            (tree_id, row["media_id"]),
        ).fetchone()
        if (
            not media
            or media["kind"] != "image"
            or not (
                0 <= row["x1"] < row["x2"] <= media["width"]
                and 0 <= row["y1"] < row["y2"] <= media["height"]
                and row["x2"] - row["x1"] == row["y2"] - row["y1"]
            )
        ):
            raise MediaError("Neveljaven profilni izrez.")


def apply_undo(c: sqlite3.Connection, tree_id: int, change: Row) -> None:
    c.execute("PRAGMA defer_foreign_keys=ON")
    for item in reversed(change["rows"]):
        table = item["table"]
        if item["before"] is None:
            where = " AND ".join(f"{key} IS ?" for key in TABLES[table])
            c.execute(
                f"DELETE FROM {table} WHERE tree_id=? AND {where}",
                (tree_id, *item["key"]),
            )
    for table in TABLES:
        for item in change["rows"]:
            if item["table"] != table or item["before"] is None:
                continue
            row = cast(Row, item["before"])
            actual_columns = {
                r["name"] for r in c.execute(f"PRAGMA table_info({table})")
            }
            if not set(row) <= actual_columns or not set(
                item["columns"]
            ) <= actual_columns - {"tree_id"}:
                raise MediaError("Neveljavna polja razveljavitve.")
            where = " AND ".join(f"{key} IS ?" for key in TABLES[table])
            exists = c.execute(
                f"SELECT 1 FROM {table} WHERE tree_id=? AND {where}",
                (tree_id, *item["key"]),
            ).fetchone()
            if exists:
                columns = item["columns"]
                assignments = ",".join(f"{key}=?" for key in columns)
                c.execute(
                    f"UPDATE {table} SET {assignments} WHERE tree_id=? AND {where}",
                    (*[row[k] for k in columns], tree_id, *item["key"]),
                )
            else:
                if item["after"] is not None:
                    if table == "media_items":
                        raise MediaError(
                            "Datoteka je bila trajno odstranjena "
                            "in je ni mogoče obnoviti."
                        )
                    raise MediaError(
                        "Zapisa ni več. Razveljavitev polja ga ne more ustvariti znova."
                    )
                if table == "family_links" and row["kind"] in {
                    "biological",
                    "adoptive",
                }:
                    occupied = c.execute(
                        "SELECT 1 FROM family_links f JOIN person_standard p "
                        "ON p.tree_id=f.tree_id AND p.person_id=f.parent_id "
                        "WHERE f.tree_id=? AND f.child_id=? AND "
                        "f.kind=? AND f.parent_id<>? "
                        "AND p.sex=(SELECT sex FROM person_standard "
                        "WHERE tree_id=? AND person_id=?)",
                        (
                            tree_id,
                            row["child_id"],
                            row["kind"],
                            row["parent_id"],
                            tree_id,
                            row["parent_id"],
                        ),
                    ).fetchone()
                    if occupied:
                        raise MediaError(
                            "Starševska povezava je zasedena. Pred "
                            "povrnitvijo jo ročno odstrani."
                        )
                row = {**row, "tree_id": tree_id}
                c.execute(
                    f"INSERT INTO {table} ({','.join(row)}) "
                    f"VALUES ({','.join('?' for _ in row)})",
                    tuple(row.values()),
                )


def person_effects(c: sqlite3.Connection, tree_id: int, person_id: int) -> Row:
    state = snapshot(c, tree_id)
    people = [r for r in state["people"] if r["id"] == person_id]
    if not people:
        raise MediaError("Osebe ni mogoče najti.")
    affected: State = {table: [] for table in TABLES}
    for table in (
        "people",
        "person_standard",
        "person_details",
        "person_events",
        "profile_photos",
    ):
        affected[table] = [
            r
            for r in state[table]
            if r["id" if table == "people" else "person_id"] == person_id
        ]
    affected["family_links"] = [
        r for r in state["family_links"] if person_id in (r["parent_id"], r["child_id"])
    ]
    affected["marriages"] = [
        r for r in state["marriages"] if person_id in (r["first_id"], r["second_id"])
    ]
    event_ids = {row["id"] for row in affected["person_events"]}
    empty_marriages = {
        row["id"]
        for row in affected["marriages"]
        if not any(
            pid is not None and pid != person_id
            for pid in (row["first_id"], row["second_id"])
        )
    }
    affected["citations"] = [
        row
        for row in state["citations"]
        if row["person_id"] == person_id
        or row["event_id"] in event_ids
        or row["marriage_id"] in empty_marriages
    ]
    affected["media_links"] = [
        row
        for row in state["media_links"]
        if (row["kind"] == "person" and row["target_id"] == person_id)
        or (row["kind"] == "marriage" and row["target_id"] in empty_marriages)
    ]
    return {
        "related_people": {
            str(row["id"]): " ".join(
                part for part in (row["given_name"], row["surname"]) if part
            )
            for row in state["people"]
        },
        "removed_marriages": sorted(empty_marriages),
        "person": people[0],
        "events": affected["person_events"],
        "links": affected["family_links"],
        "marriages": affected["marriages"],
        "material_links": affected["media_links"],
        "snapshot": affected,
    }


def delete_person(c: sqlite3.Connection, tree_id: int, person_id: int) -> None:
    c.execute(
        "DELETE FROM media_links WHERE tree_id=? AND kind='person' AND target_id=?",
        (tree_id, person_id),
    )
    c.execute(
        "DELETE FROM citations WHERE tree_id=? AND (person_id=? OR event_id IN "
        "(SELECT id FROM person_events WHERE tree_id=? AND person_id=?))",
        (tree_id, person_id, tree_id, person_id),
    )
    c.execute(
        "DELETE FROM family_links WHERE tree_id=? AND (parent_id=? OR child_id=?)",
        (tree_id, person_id, person_id),
    )
    for column in ("first_id", "second_id"):
        c.execute(
            f"UPDATE marriages SET {column}=NULL WHERE tree_id=? AND {column}=?",
            (tree_id, person_id),
        )
    empty = [
        r[0]
        for r in c.execute(
            "SELECT id FROM marriages WHERE tree_id=? AND first_id IS NULL AND "
            "second_id IS NULL",
            (tree_id,),
        )
    ]
    for marriage_id in empty:
        c.execute(
            "DELETE FROM citations WHERE tree_id=? AND marriage_id=?",
            (tree_id, marriage_id),
        )
        c.execute(
            "DELETE FROM media_links WHERE tree_id=? AND kind='marriage' AND "
            "target_id=?",
            (tree_id, marriage_id),
        )
        c.execute(
            "DELETE FROM marriages WHERE tree_id=? AND id=?", (tree_id, marriage_id)
        )
    c.execute("DELETE FROM people WHERE tree_id=? AND id=?", (tree_id, person_id))
