"""Versioned per-tree ZIP archives with staged and validated replacement."""

import copy
import hashlib
import io
import json
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from contextlib import suppress
from pathlib import Path
from typing import cast

from .media import MediaRepository
from .normalization import MediaError, normalize
from .recovery import TABLES, Row, State, snapshot, validate_state

FORMAT = "rodovnik-tree"
VERSION = 1


def digest(state: State) -> str:
    canonical = {
        table: sorted(rows, key=lambda row: json.dumps(row, sort_keys=True))
        for table, rows in state.items()
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()


def without_trash(state: State) -> State:
    """Project active material and its references without mutating the snapshot."""
    state = copy.deepcopy(state)
    # Exclude trash and all of its dependent selections/references from exports.
    discarded = {
        item["id"] for item in state["media_items"] if item["state"] == "trash"
    }
    discarded_paths = {
        item["path"] for item in state["media_items"] if item["id"] in discarded
    }
    for table in ("media_items", "media_links", "profile_photos"):
        key = "id" if table == "media_items" else "media_id"
        state[table] = [row for row in state[table] if row[key] not in discarded]
    for source in state["sources"]:
        if source["crop_path"] in discarded_paths:
            source["crop_path"] = ""
    return state


def export_archive(
    repository: MediaRepository,
    tree_id: int,
    export_info: Row | None = None,
    warnings: list[str] | None = None,
) -> bytes:
    output = io.BytesIO()
    with repository.edit_transaction() as c:
        state = snapshot(c, tree_id)
        tree = c.execute(
            "SELECT name,icon,color FROM trees WHERE id=?", (tree_id,)
        ).fetchone()
        if tree is None:
            raise MediaError("Drevesa ni mogoče najti.")
        state = without_trash(state)
        unavailable: State = {table: [] for table in TABLES}
        missing = {
            str(item["id"])
            for item in state["media_items"]
            if not repository.file_path(item).is_file()
        }
        missing_paths = {
            item["path"] for item in state["media_items"] if str(item["id"]) in missing
        }
        for table in ("media_items", "media_links", "profile_photos"):
            key = "id" if table == "media_items" else "media_id"
            unavailable[table] = [
                row for row in state[table] if str(row[key]) in missing
            ]
            state[table] = [row for row in state[table] if str(row[key]) not in missing]
        for source in state["sources"]:
            if source["crop_path"] in missing_paths:
                unavailable["sources"].append(dict(source))
                source["crop_path"] = ""
        notices = [
            "Manjka datoteka gradiva: " + str(item.get("title") or item["id"])
            for item in unavailable["media_items"]
        ]
        if warnings is not None:
            warnings.extend(notices)
        manifest: Row = {
            "format": FORMAT,
            "version": VERSION,
            "name": tree[0],
            "tree_style": {"icon": tree["icon"], "color": tree["color"]},
            "tables": state,
            "files": [],
            "warnings": notices,
            "unavailable": unavailable,
        }
        if export_info:
            manifest["export"] = export_info
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for item in state["media_items"]:
                path = repository.file_path(item)
                content = path.read_bytes()
                member = "files/" + str(item["id"]) + path.suffix
                manifest["files"].append(
                    {
                        "media_id": item["id"],
                        "member": member,
                        "sha256": hashlib.sha256(content).hexdigest(),
                    }
                )
                archive.writestr(member, content)
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
            if notices:
                archive.writestr(
                    "MANJKAJOCE-DATOTEKE.txt",
                    "\n".join(notices) + "\nPodatki in povezave manjkajočih gradiv so "
                    "ohranjeni v manifest.json / unavailable; "
                    "pri obnovitvi niso aktivirani.",
                )
    return output.getvalue()


def read_archive(path: Path, work: Path) -> tuple[State, dict[str, Path]]:
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            names = [entry.filename for entry in members]
            if (
                len(names) != len(set(names))
                or len(names) > 10001
                or sum(entry.file_size for entry in members) > 2 * 1024**3
            ):
                raise MediaError(
                    "Arhiv presega omejitve ali vsebuje podvojene datoteke."
                )
            if (
                "manifest.json" not in names
                or archive.getinfo("manifest.json").file_size > 32 * 1024**2
            ):
                raise MediaError("Arhiv nima veljavnega manifesta.")
            manifest = cast(Row, json.loads(archive.read("manifest.json")))
            if manifest["format"] != FORMAT or manifest["version"] != VERSION:
                raise MediaError("Nepodprt format ali različica kopije.")
            raw_state: object = manifest["tables"]
            if not isinstance(raw_state, dict):
                raise MediaError("Neveljavni podatki kopije.")
            raw_tables = cast(dict[str, object], raw_state)
            if set(raw_tables) != set(TABLES) or not all(
                isinstance(rows, list) for rows in raw_tables.values()
            ):
                raise MediaError("Arhiv nima vseh podatkov drevesa.")
            state = cast(State, raw_tables)
            files: dict[str, Path] = {}
            expected = {"manifest.json"}
            if manifest.get("warnings"):
                expected.add("MANJKAJOCE-DATOTEKE.txt")
            media = {str(row["id"]): row for row in state["media_items"]}
            if len(media) != len(state["media_items"]):
                raise MediaError("Podvojena identiteta gradiva.")
            for index, record in enumerate(manifest["files"]):
                member = record["member"]
                if (
                    not isinstance(member, str)
                    or not member.startswith("files/")
                    or len(Path(member).parts) != 2
                    or ".." in Path(member).parts
                ):
                    raise MediaError("Neveljavna relativna pot v kopiji.")
                item = media[str(record["media_id"])]
                if (
                    not isinstance(item["id"], str)
                    or not item["id"].isalnum()
                    or len(item["id"]) > 128
                ):
                    raise MediaError("Neveljavna identiteta gradiva.")
                if str(item["id"]) in files:
                    raise MediaError("Podvojena datoteka gradiva.")
                content = archive.read(member)
                if hashlib.sha256(content).hexdigest() != record["sha256"]:
                    raise MediaError("Poškodovana datoteka v kopiji.")
                folder = work / str(index)
                folder.mkdir()
                source = folder / "input"
                source.write_bytes(content)
                prepared = normalize(source, folder, 7200)
                if prepared.path.read_bytes() != content:
                    raise MediaError(
                        "Kopija mora vsebovati samo končne normalizirane datoteke."
                    )
                if (
                    prepared.kind != item["kind"]
                    or prepared.mime != item["mime"]
                    or prepared.width != item["width"]
                    or prepared.height != item["height"]
                    or Path(member).suffix.lower()
                    not in {".jpg", ".jpeg", ".png", ".pdf", ".mp3", ".mp4"}
                ):
                    raise MediaError(
                        "Datoteka ne ustreza podatkom ali dovoljenemu končnemu formatu."
                    )
                final = folder / ("validated" + Path(member).suffix.lower())
                final.write_bytes(content)
                files[str(item["id"])] = final
                expected.add(member)
            if set(names) != expected or set(files) != set(media):
                raise MediaError("Kopija ima manjkajoče ali nepričakovane datoteke.")
            return state, files
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError, OSError) as error:
        raise MediaError("Kopija je poškodovana ali ima neveljavne podatke.") from error


def insert_state(c: sqlite3.Connection, tree_id: int, state: State) -> None:
    c.execute("PRAGMA defer_foreign_keys=ON")
    for table in TABLES:
        columns = {row["name"] for row in c.execute(f"PRAGMA table_info({table})")}
        for original in state[table]:
            if set(original) != columns:
                raise MediaError("Polja kopije ne ustrezajo podprtemu formatu.")
            row = {**original, "tree_id": tree_id}
            c.execute(
                f"INSERT INTO {table} ({','.join(row)}) "
                f"VALUES ({','.join('?' for _ in row)})",
                tuple(row.values()),
            )


def prepare_archive(
    repository: MediaRepository, tree_id: int, archive: Path, work: Path
) -> tuple[State, dict[str, Path]]:
    try:
        state, files = read_archive(archive, work)
        with tempfile.TemporaryDirectory() as folder:
            candidate = MediaRepository(Path(folder) / "validate.db")
            candidate.initialize_family()
            candidate.initialize_media()
            candidate.create_tree("Preverjanje kopije")
            with candidate.edit_transaction() as c:
                insert_state(c, 1, state)
                for item in state["media_items"]:
                    # Validate staged files through the candidate's references.
                    path = (
                        candidate.media_root
                        / "1"
                        / (str(item["id"]) + files[str(item["id"])].suffix)
                    )
                    path.parent.mkdir(exist_ok=True)
                    shutil.copyfile(files[str(item["id"])], path)
                    c.execute(
                        "UPDATE media_items SET path=? WHERE tree_id=1 AND id=?",
                        (path.relative_to(candidate.media_root).as_posix(), item["id"]),
                    )
                validate_state(c, 1, candidate)
        return state, files
    except (sqlite3.Error, TypeError, KeyError, ValueError) as error:
        raise MediaError(
            "Kopija nima veljavnih podatkov ali referenc: " + str(error)
        ) from error


def restore_archive(
    repository: MediaRepository,
    tree_id: int,
    state: State,
    files: dict[str, Path],
    expected: Row,
    overwritten_path: Path | None = None,
    export_info: Row | None = None,
) -> str | None:
    created: list[Path] = []
    try:
        with repository.edit_transaction() as c:
            previous = snapshot(c, tree_id)
            current = {
                "generation": repository.generation(c, tree_id),
                "digest": digest(previous),
            }
            if current != expected:
                return None
            if overwritten_path is not None:
                # The exported state and replaced state share this writer transaction.
                overwritten_path.write_bytes(
                    export_archive(repository, tree_id, export_info)
                )
                overwritten_path.with_suffix(".json").write_text(
                    json.dumps(export_info or {})
                )
            state = json.loads(json.dumps(state))
            path_map: dict[str, str] = {}
            for item in state["media_items"]:
                source = files[str(item["id"])]
                relative = Path(str(tree_id)) / (uuid.uuid4().hex + source.suffix)
                target = repository.media_root / relative
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(source, target)
                created.append(target)
                path_map[item["path"]] = relative.as_posix()
                item["path"] = relative.as_posix()
            for source in state["sources"]:
                source["crop_path"] = path_map.get(
                    source["crop_path"], source["crop_path"]
                )
            c.execute("PRAGMA defer_foreign_keys=ON")
            for table in reversed(TABLES):
                c.execute(f"DELETE FROM {table} WHERE tree_id=?", (tree_id,))
            insert_state(c, tree_id, state)
            generation = uuid.uuid4().hex
            c.execute(
                "INSERT INTO restored_trees(tree_id) VALUES (?) ON CONFLICT DO NOTHING",
                (tree_id,),
            )
            c.execute(
                "UPDATE media_generation SET generation=? WHERE tree_id=?",
                (generation, tree_id),
            )
            c.execute(
                "UPDATE media_jobs SET status='cancelled' WHERE tree_id=? AND "
                "status IN ('queued','processing')",
                (tree_id,),
            )
            validate_state(c, tree_id, repository)
    except BaseException:
        if overwritten_path is not None:
            overwritten_path.unlink(missing_ok=True)
            overwritten_path.with_suffix(".json").unlink(missing_ok=True)
        for path in created:
            path.unlink(missing_ok=True)
        raise
    # Old files are removed only after the new references have committed.
    for item in previous["media_items"]:
        with suppress(OSError):
            repository.file_path(item).unlink(missing_ok=True)
    cache = repository.media_root / "cache" / str(tree_id)
    if cache.exists():
        with suppress(OSError):
            shutil.rmtree(cache)
    return generation
