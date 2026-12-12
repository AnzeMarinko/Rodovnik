"""Human-readable restore differences, grouped by person, event or owned record."""

import copy
import hashlib
from pathlib import Path

from .archives import without_trash
from .media import MediaRepository
from .recovery import Row, State, changes

LABELS = {
    "given_name": "Ime",
    "surname": "Priimek",
    "sex": "Spol",
    "occupation": "Poklic",
    "residence": "Kraj bivanja",
    "description": "Opis",
    "preferred_name": "Prikazno ime",
    "name_variants_json": "Različice imen",
    "extra_json": "Dodatni podatki",
    "event_type": "Dogodek",
    "date_json": "Datum",
    "place": "Kraj",
    "first_id": "Prvi partner",
    "second_id": "Drugi partner",
    "divorced": "Ločitev",
    "divorce_date_json": "Datum ločitve",
    "parent_id": "Starš ali skrbnik",
    "child_id": "Otrok",
    "kind": "Vrsta",
    "title": "Naslov",
    "date_text": "Datum ali obdobje",
    "state": "Stanje",
    "mime": "Format",
    "width": "Širina",
    "height": "Višina",
    "metadata": "Metapodatki",
    "path": "Vsebina datoteke",
    "person_id": "Oseba",
    "source_id": "Vir",
    "media_id": "Gradivo",
    "event_id": "Dogodek",
    "marriage_id": "Zakon",
    "field": "Podatek",
    "target_id": "Povezani zapis",
    "parish": "Župnija",
    "book": "Knjiga",
    "page": "Stran",
    "url": "Povezava",
    "crop_path": "Izrezek",
    "note": "Opomba",
    "x1": "Levi rob",
    "x2": "Desni rob",
    "y1": "Zgornji rob",
    "y2": "Spodnji rob",
}
ENTITIES = {
    "people": ("person", "Oseba"),
    "person_standard": ("person", "Oseba"),
    "person_details": ("person", "Oseba"),
    "person_events": ("event", "Dogodek"),
    "marriages": ("marriage", "Zakon"),
    "family_links": ("link", "Sorodstvena vez"),
    "sources": ("source", "Vir"),
    "citations": ("citation", "Navedba vira"),
    "media_items": ("media", "Gradivo"),
    "media_links": ("media_link", "Povezava gradiva"),
    "profile_photos": ("profile", "Profilna fotografija"),
}
WORDS = {
    "male": "Moški",
    "female": "Ženski",
    "birth": "Rojstvo",
    "death": "Smrt",
    "biological": "Biološki starš",
    "adoptive": "Posvojitelj",
    "foster": "Rejnik",
    "guardian": "Skrbnik",
    "active": "V zbirki",
    "trash": "V košu",
    "person": "Oseba",
    "source": "Vir",
    "marriage": "Zakon",
    "image": "Slika",
    "document": "Dokument",
    "audio": "Zvok",
    "video": "Video",
}


def normalized(state: State, files: dict[str, Path]) -> State:
    result = copy.deepcopy(state)
    paths = {row["path"]: "gradivo:" + row["id"] for row in result["media_items"]}
    for row in result["media_items"]:
        try:
            with files[row["id"]].open("rb") as stream:
                row["path"] = hashlib.file_digest(stream, "sha256").hexdigest()
        except FileNotFoundError:
            row["path"] = "Manjkajoča datoteka"
    for row in result["sources"]:
        row["crop_path"] = paths.get(row["crop_path"], row["crop_path"])
    return result


def display_value(
    column: str, value: object, table: str, state: State, record: Row | None = None
) -> object:
    import json

    if value is None:
        return None
    if column.endswith("_json") and isinstance(value, str):
        return json.loads(value)
    if column == "divorced":
        return bool(value)
    if column == "field" and isinstance(value, str):
        return LABELS.get(value, WORDS.get(value, value))
    if column == "path":
        return "Datoteka"  # File content differences are identified by their hashes.
    if column in {"person_id", "first_id", "second_id", "parent_id", "child_id"} or (
        column == "target_id"
        and table == "media_links"
        and record is not None
        and record["kind"] == "person"
    ):
        person = next((p for p in state["people"] if p["id"] == value), None)
        if person:
            return " ".join(filter(None, (person["given_name"], person["surname"])))
    if column in {"source_id", "media_id"}:
        target = "sources" if column == "source_id" else "media_items"
        record = next((r for r in state[target] if r["id"] == value), None)
        if record:
            return record["title"]
    if column == "target_id" and record:
        target = {"source": "sources", "marriage": "marriages"}.get(
            str(record.get("kind"))
        )
        if target:
            linked = next((item for item in state[target] if item["id"] == value), None)
            if linked:
                return linked.get("title") or "Zakon " + str(value)
    if (
        column == "crop_path"
        and isinstance(value, str)
        and value.startswith("gradivo:")
    ):
        linked = next(
            (
                item
                for item in state["media_items"]
                if item["id"] == value.removeprefix("gradivo:")
            ),
            None,
        )
        return linked["title"] if linked else value
    if column == "kind" and table == "sources":
        from .family import SOURCE_KINDS

        return SOURCE_KINDS.get(str(value), str(value))
    if isinstance(value, str) and column in {"sex", "event_type", "kind", "state"}:
        return WORDS.get(value, value)
    return value


def restore_differences(
    repository: MediaRepository, before: State, after: State, files: dict[str, Path]
) -> list[Row]:
    before, after = without_trash(before), without_trash(after)
    current_files = {
        row["id"]: repository.file_path(row) for row in before["media_items"]
    }
    left, right = normalized(before, current_files), normalized(after, files)
    groups: dict[str, Row] = {}
    for row in changes(left, right, "preview")["rows"]:
        table = row["table"]
        entity, title = ENTITIES[table]
        record = row["after"] or row["before"]
        identity = (
            record["id"]
            if table == "people"
            else record["person_id"]
            if entity == "person"
            else str(row["key"])
        )
        key = entity + ":" + str(identity)
        if entity == "person":
            exists_before = any(p["id"] == identity for p in before["people"])
            exists_after = any(p["id"] == identity for p in after["people"])
        else:
            exists_before, exists_after = (
                row["before"] is not None,
                row["after"] is not None,
            )
        status = (
            "added"
            if not exists_before
            else "removed"
            if not exists_after
            else "changed"
        )
        group = groups.setdefault(
            key,
            {
                "entity": entity,
                "record_id": record.get("id"),
                "label": row["context"].get("label") or title,
                "title": title,
                "status": status,
                "fields": [],
            },
        )
        for column in row["columns"]:
            if column in {"id", "tree_id", "version"} or (
                column == "person_id" and entity == "person"
            ):
                continue
            old = row["before"].get(column) if row["before"] else None
            new = row["after"].get(column) if row["after"] else None
            if old in (None, "", "[]") and new in (None, "", "[]"):
                continue
            kind = (
                "added"
                if old in (None, "", "[]")
                else "removed"
                if new in (None, "", "[]")
                else "changed"
            )
            previous = display_value(column, old, table, before, row["before"])
            incoming = display_value(column, new, table, after, row["after"])
            if column == "path":
                previous = "Prejšnja datoteka" if old else None
                incoming = "Datoteka iz kopije" if new else None
            group["fields"].append(
                {
                    "field": column,
                    "label": LABELS.get(column, column),
                    "before": previous,
                    "after": incoming,
                    "status": kind,
                }
            )
    order = {
        entity: index
        for index, entity in enumerate(
            dict.fromkeys(value[0] for value in ENTITIES.values())
        )
    }
    return sorted(
        groups.values(),
        key=lambda item: (order[item["entity"]], item["label"].casefold()),
    )
