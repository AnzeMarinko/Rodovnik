"""Tree-owned normalized material, reversible associations and profile selections."""

import hashlib
import io
import json
import shutil
import sqlite3
import uuid
from contextlib import suppress
from pathlib import Path
from typing import cast

from PIL import Image, ImageOps

from .family import FamilyRepository
from .normalization import MediaError, PreparedMedia

_SCHEMA = """
CREATE TABLE IF NOT EXISTS restored_trees (
 tree_id INTEGER PRIMARY KEY REFERENCES trees(id));
CREATE TABLE IF NOT EXISTS media_generation (
 tree_id INTEGER PRIMARY KEY REFERENCES trees(id), generation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS media_items (
 tree_id INTEGER NOT NULL, id TEXT NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL,
 mime TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
  date_text TEXT NOT NULL,
 width INTEGER NOT NULL, height INTEGER NOT NULL, metadata TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'active', version INTEGER NOT NULL DEFAULT 1,
 PRIMARY KEY(tree_id,id), FOREIGN KEY(tree_id) REFERENCES trees(id));
CREATE TABLE IF NOT EXISTS media_links (
 tree_id INTEGER NOT NULL, media_id TEXT NOT NULL, kind TEXT NOT NULL,
  target_id INTEGER NOT NULL,
 PRIMARY KEY(tree_id,media_id,kind,target_id),
 FOREIGN KEY(tree_id,media_id) REFERENCES media_items(tree_id,id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS profile_photos (
 tree_id INTEGER NOT NULL, person_id INTEGER NOT NULL, media_id TEXT NOT NULL,
 x1 INTEGER NOT NULL,x2 INTEGER NOT NULL,y1 INTEGER NOT NULL,y2 INTEGER NOT NULL,
 PRIMARY KEY(tree_id,person_id),
 FOREIGN KEY(tree_id,person_id) REFERENCES people(tree_id,id) ON DELETE CASCADE,
 FOREIGN KEY(tree_id,media_id) REFERENCES media_items(tree_id,id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS media_jobs (
 id TEXT PRIMARY KEY, tree_id INTEGER NOT NULL, generation TEXT NOT NULL,
 payload TEXT NOT NULL, status TEXT NOT NULL,
  error TEXT NOT NULL DEFAULT '', media_id TEXT,
 FOREIGN KEY(tree_id) REFERENCES trees(id));
"""


class MediaRepository(FamilyRepository):
    def initialize_media(self) -> None:
        self.media_root = self.path.parent / "media"
        self.media_root.mkdir(exist_ok=True)
        with self._connection() as c:
            c.executescript(_SCHEMA)
        self._finish_purge()
        with self._connection() as c:
            deleted_ids = [row[0] for row in c.execute("SELECT id FROM deleted_trees")]
        for tree_id in deleted_ids:
            self._remove_tree_files(tree_id)
        # Publication and orphan cleanup share the database's writer lock.
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            referenced = {
                cast(str, row[0]) for row in c.execute("SELECT path FROM media_items")
            }
            for folder in self.media_root.iterdir():
                if folder.is_dir() and folder.name.isdigit():
                    for file in folder.iterdir():
                        if (
                            file.is_file()
                            and file.relative_to(self.media_root).as_posix()
                            not in referenced
                        ):
                            file.unlink(missing_ok=True)

    def _remove_tree_files(self, tree_id: int) -> None:
        for folder in (
            self.media_root / str(tree_id),
            self.media_root / "cache" / str(tree_id),
        ):
            if folder.exists():
                shutil.rmtree(folder)

    @staticmethod
    def _tree_counts(c: sqlite3.Connection, tree_id: int) -> dict[str, int]:
        def count(table: str) -> int:
            return int(
                c.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE tree_id=?", (tree_id,)
                ).fetchone()[0]
            )

        return {
            "people": count("people"),
            "connections": count("family_links") + count("marriages"),
            "media": count("media_items"),
        }

    def tree_counts(self, tree_id: int) -> dict[str, int]:
        with self._connection() as c:
            return self._tree_counts(c, tree_id)

    def delete_tree(self, tree_id: int, expected_counts: dict[str, int]) -> bool:
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            if (
                c.execute("SELECT 1 FROM trees WHERE id=?", (tree_id,)).fetchone()
                is None
            ):
                return False
            if self._tree_counts(c, tree_id) != expected_counts:
                return False
            c.execute("INSERT INTO deleted_trees VALUES (?)", (tree_id,))
            for table in (
                "restored_trees",
                "media_jobs",
                "profile_photos",
                "media_links",
                "media_items",
                "media_generation",
                "citations",
                "family_links",
                "marriages",
                "sources",
                "person_events",
                "person_details",
                "person_standard",
                "people",
            ):
                c.execute(f"DELETE FROM {table} WHERE tree_id=?", (tree_id,))
            c.execute("DELETE FROM trees WHERE id=?", (tree_id,))
        self._remove_tree_files(tree_id)
        return True

    def generation(self, c: sqlite3.Connection, tree_id: int) -> str:
        c.execute(
            "INSERT OR IGNORE INTO media_generation VALUES (?,?)",
            (tree_id, uuid.uuid4().hex),
        )
        return cast(
            str,
            c.execute(
                "SELECT generation FROM media_generation WHERE tree_id=?", (tree_id,)
            ).fetchone()[0],
        )

    @staticmethod
    def target_exists(
        c: sqlite3.Connection, tree_id: int, kind: str, target: int
    ) -> bool:
        table = {"person": "people", "marriage": "marriages", "source": "sources"}.get(
            kind
        )
        return (
            table is not None
            and c.execute(
                f"SELECT 1 FROM {table} WHERE tree_id=? AND id=?", (tree_id, target)
            ).fetchone()
            is not None
        )

    def begin_upload(
        self, tree_id: int, job_id: str, payload: dict[str, object]
    ) -> None:
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            if (
                c.execute(
                    "SELECT COUNT(*) FROM media_jobs WHERE status IN "
                    "('queued','processing')"
                ).fetchone()[0]
                >= 4
            ):
                raise MediaError(
                    "Čakalna vrsta obdelav je polna. Počakaj na pripravo gradiva."
                )
            for kind, target in cast(list[list[object]], payload["links"]):
                if not self.target_exists(
                    c, tree_id, cast(str, kind), cast(int, target)
                ):
                    raise MediaError("Povezava gradiva ne pripada temu drevesu.")
            replace = payload.get("replace_id")
            if (
                replace
                and c.execute(
                    "SELECT 1 FROM media_items WHERE tree_id=? AND id=? AND "
                    "state='active'",
                    (tree_id, cast(str, replace)),
                ).fetchone()
                is None
            ):
                raise MediaError("Gradiva za zamenjavo ni mogoče najti.")
            c.execute(
                "INSERT INTO "
                "media_jobs(id,tree_id,generation,payload,status) VALUES "
                "(?,?,?,?,?)",
                (
                    job_id,
                    tree_id,
                    self.generation(c, tree_id),
                    json.dumps(payload),
                    "queued",
                ),
            )

    def job(self, tree_id: int, job_id: str) -> dict[str, object] | None:
        with self._connection() as c:
            row = c.execute(
                "SELECT * FROM media_jobs WHERE tree_id=? AND id=?", (tree_id, job_id)
            ).fetchone()
            return dict(row) if row else None

    def job_status(self, job_id: str, status: str, error: str = "") -> bool:
        with self._connection() as c:
            return (
                c.execute(
                    "UPDATE media_jobs SET status=?,error=? WHERE id=? AND "
                    "status IN ('queued','processing')",
                    (status, error, job_id),
                ).rowcount
                == 1
            )

    def publish(self, job_id: str, prepared: PreparedMedia) -> str | None:
        destination: Path | None = None
        old_path: Path | None = None
        try:
            with self._connection() as c:
                if not c.in_transaction:
                    c.execute("BEGIN IMMEDIATE")
                job = c.execute(
                    "SELECT * FROM media_jobs WHERE id=?", (job_id,)
                ).fetchone()
                if job is None or job["status"] not in {"queued", "processing"}:
                    return None
                tree_id = cast(int, job["tree_id"])
                if job["generation"] != self.generation(c, tree_id):
                    raise MediaError(
                        "Drevo je bilo med obdelavo obnovljeno. Datoteko dodaj znova."
                    )
                payload = cast(dict[str, object], json.loads(job["payload"]))
                media_id = cast(str, payload.get("replace_id")) or uuid.uuid4().hex
                existing = c.execute(
                    "SELECT * FROM media_items WHERE tree_id=? AND id=?",
                    (tree_id, media_id),
                ).fetchone()
                if payload.get("replace_id") and (
                    existing is None
                    or existing["state"] != "active"
                    or existing["version"] != payload.get("expected_version")
                ):
                    raise MediaError(
                        "Gradivo je bilo med obdelavo spremenjeno. Ponovi zamenjavo."
                    )
                relative = Path(str(tree_id)) / (
                    uuid.uuid4().hex + prepared.path.suffix
                )
                destination = self.media_root / relative
                destination.parent.mkdir(exist_ok=True)
                prepared.path.replace(destination)
                if existing:
                    old_path = self.media_root / cast(str, existing["path"])
                    c.execute(
                        "UPDATE sources SET crop_path=? WHERE tree_id=? AND "
                        "crop_path=?",
                        (relative.as_posix(), tree_id, existing["path"]),
                    )
                    c.execute(
                        "UPDATE media_items SET "
                        "path=?,kind=?,mime=?,width=?,height=?,metadata=?,"
                        "version=version+1 WHERE tree_id=? AND id=?",
                        (
                            relative.as_posix(),
                            prepared.kind,
                            prepared.mime,
                            prepared.width,
                            prepared.height,
                            prepared.metadata,
                            tree_id,
                            media_id,
                        ),
                    )
                    c.execute(
                        "DELETE FROM profile_photos WHERE tree_id=? AND media_id=?",
                        (tree_id, media_id),
                    )
                else:
                    c.execute(
                        "INSERT INTO media_items VALUES "
                        "(?,?,?,?,?,?,?,?,?,?,?, 'active',1)",
                        (
                            tree_id,
                            media_id,
                            relative.as_posix(),
                            prepared.kind,
                            prepared.mime,
                            payload.get("title", ""),
                            payload.get("description", ""),
                            payload.get("date_text", ""),
                            prepared.width,
                            prepared.height,
                            prepared.metadata,
                        ),
                    )
                for kind, target in cast(list[list[object]], payload["links"]):
                    if self.target_exists(
                        c, tree_id, cast(str, kind), cast(int, target)
                    ):
                        c.execute(
                            "INSERT OR IGNORE INTO media_links VALUES (?,?,?,?)",
                            (tree_id, media_id, kind, target),
                        )
                        if (
                            kind == "source"
                            and prepared.kind == "image"
                            and not c.execute(
                                "SELECT crop_path FROM sources WHERE "
                                "tree_id=? AND id=?",
                                (tree_id, target),
                            ).fetchone()[0]
                        ):
                            c.execute(
                                "UPDATE sources SET crop_path=? WHERE "
                                "tree_id=? AND id=?",
                                (relative.as_posix(), tree_id, target),
                            )
                c.execute(
                    "UPDATE media_jobs SET status='ready',media_id=? WHERE id=?",
                    (media_id, job_id),
                )
            destination = None
            if old_path:
                # Startup retries cleanup of unreferenced committed versions.
                with suppress(OSError):
                    old_path.unlink(missing_ok=True)
            return media_id
        except BaseException:
            if destination:
                destination.unlink(missing_ok=True)
            raise

    def items(self, tree_id: int, state: str = "active") -> list[dict[str, object]]:
        with self._connection() as c:
            records = [
                dict(row)
                for row in c.execute(
                    "SELECT * FROM media_items WHERE tree_id=? AND state=? "
                    "ORDER BY rowid DESC",
                    (tree_id, state),
                )
            ]
            for record in records:
                links = [
                    dict(row)
                    for row in c.execute(
                        "SELECT kind,target_id FROM media_links WHERE "
                        "tree_id=? AND media_id=?",
                        (tree_id, record["id"]),
                    )
                    if self.target_exists(
                        c, tree_id, cast(str, row["kind"]), cast(int, row["target_id"])
                    )
                ]
                record["links"] = links
                record["missing_fields"] = [
                    label
                    for key, label in (
                        ("title", "naslov"),
                        ("description", "opis"),
                        ("date_text", "datum/obdobje"),
                    )
                    if not str(record[key]).strip()
                ]
                record["incomplete"] = bool(record["missing_fields"])
            return records

    def item(self, tree_id: int, media_id: str) -> dict[str, object] | None:
        with self._connection() as c:
            row = c.execute(
                "SELECT * FROM media_items WHERE tree_id=? AND id=?",
                (tree_id, media_id),
            ).fetchone()
            return dict(row) if row else None

    def file_path(self, item: dict[str, object]) -> Path:
        return self.media_root / cast(str, item["path"])

    def edit_item(
        self,
        tree_id: int,
        media_id: str,
        expected: int,
        fields: dict[str, str],
        links: list[tuple[str, int]],
    ) -> bool:
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                "SELECT version,state FROM media_items WHERE tree_id=? AND id=?",
                (tree_id, media_id),
            ).fetchone()
            if row is None or row["version"] != expected or row["state"] != "active":
                return False
            for kind, target in links:
                if not self.target_exists(c, tree_id, kind, target):
                    raise MediaError("Povezava gradiva ne pripada temu drevesu.")
            c.execute(
                "UPDATE media_items SET "
                "title=?,description=?,date_text=?,version=version+1 WHERE "
                "tree_id=? AND id=?",
                (
                    fields["title"],
                    fields["description"],
                    fields["date_text"],
                    tree_id,
                    media_id,
                ),
            )
            c.execute(
                "DELETE FROM media_links WHERE tree_id=? AND media_id=?",
                (tree_id, media_id),
            )
            c.executemany(
                "INSERT INTO media_links VALUES (?,?,?,?)",
                [(tree_id, media_id, k, t) for k, t in links],
            )
            return True

    def unlink(self, tree_id: int, media_id: str, kind: str, target: int) -> None:
        with self._connection() as c:
            c.execute(
                "DELETE FROM media_links WHERE tree_id=? AND media_id=? AND "
                "kind=? AND target_id=?",
                (tree_id, media_id, kind, target),
            )
            c.execute(
                "UPDATE media_items SET version=version+1 WHERE tree_id=? AND id=?",
                (tree_id, media_id),
            )

    def transition(
        self,
        tree_id: int,
        media_id: str,
        expected: str,
        state: str,
        version: int | None = None,
    ) -> bool:
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            condition = " AND version=?" if version is not None else ""
            args: tuple[object, ...] = (state, tree_id, media_id, expected)
            if version is not None:
                args += (version,)
            return (
                c.execute(
                    "UPDATE media_items SET state=?,version=version+1 WHERE "
                    "tree_id=? AND id=? AND state=?" + condition,
                    args,
                ).rowcount
                == 1
            )

    def _finish_purge(self, tree_id: int | None = None) -> None:
        with self._connection() as c:
            query = "SELECT tree_id,id,path FROM media_items WHERE state='purging'"
            args: tuple[int, ...] = () if tree_id is None else (tree_id,)
            if tree_id is not None:
                query += " AND tree_id=?"
            rows = c.execute(query, args).fetchall()
        for row in rows:
            (self.media_root / cast(str, row["path"])).unlink(missing_ok=True)
            cache = self.media_root / "cache" / str(row["tree_id"])
            if cache.exists():
                shutil.rmtree(cache)
            with self._connection() as c:
                c.execute(
                    "DELETE FROM media_items WHERE tree_id=? AND id=? AND "
                    "state='purging'",
                    (row["tree_id"], row["id"]),
                )

    def empty_trash(self, tree_id: int, expected_ids: set[str] | None = None) -> bool:
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            rows = c.execute(
                "SELECT id FROM media_items WHERE tree_id=? AND state='trash'",
                (tree_id,),
            ).fetchall()
            if (
                expected_ids is not None
                and {cast(str, r["id"]) for r in rows} != expected_ids
            ):
                return False
            c.execute(
                "UPDATE media_items SET state='purging' WHERE tree_id=? AND "
                "state='trash'",
                (tree_id,),
            )
        # A committed purge intent resumes after interruption.
        self._finish_purge(tree_id)
        return True

    def profile_selections(self, tree_id: int) -> dict[int, dict[str, object]]:
        with self._connection() as c:
            return {
                cast(int, row["person_id"]): dict(row)
                for row in c.execute(
                    "SELECT * FROM profile_photos WHERE tree_id=?", (tree_id,)
                )
            }

    def profiles(self, tree_id: int) -> dict[int, dict[str, object]]:
        with self._connection() as c:
            return {
                cast(int, row["person_id"]): dict(row)
                for row in c.execute(
                    """
                SELECT p.* FROM profile_photos p
                JOIN media_items m ON m.tree_id=p.tree_id AND m.id=p.media_id
                JOIN media_links l ON l.tree_id=p.tree_id AND l.media_id=p.media_id
                    AND l.kind='person' AND l.target_id=p.person_id
                WHERE p.tree_id=? AND m.state='active' AND m.kind='image'
            """,
                    (tree_id,),
                )
            }

    def set_profile(
        self, tree_id: int, person_id: int, value: dict[str, object], expected: object
    ) -> tuple[bool, object]:
        with self._connection() as c:
            if not c.in_transaction:
                c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                "SELECT media_id,x1,x2,y1,y2 FROM profile_photos WHERE "
                "tree_id=? AND person_id=?",
                (tree_id, person_id),
            ).fetchone()
            current: object = dict(row) if row else None
            if current != expected:
                return False, current
            media_id = value.get("media_id")
            if not isinstance(media_id, str):
                raise MediaError("Izberi veljavno sliko.")
            media = c.execute(
                "SELECT * FROM media_items WHERE tree_id=? AND id=? AND "
                "state='active' AND kind='image'",
                (tree_id, media_id),
            ).fetchone()
            link = c.execute(
                "SELECT 1 FROM media_links WHERE tree_id=? AND media_id=? "
                "AND kind='person' AND target_id=?",
                (tree_id, media_id, person_id),
            ).fetchone()
            if not media or not link:
                raise MediaError(
                    "Profilna slika mora biti povezana z osebo istega drevesa."
                )
            coordinates = [value.get(k) for k in ("x1", "x2", "y1", "y2")]
            if not all(
                isinstance(v, int) and not isinstance(v, bool) for v in coordinates
            ):
                raise MediaError("Izrez potrebuje celoštevilske koordinate slike.")
            x1, x2, y1, y2 = cast(list[int], coordinates)
            if not (
                0 <= x1 < x2 <= media["width"]
                and 0 <= y1 < y2 <= media["height"]
                and x2 - x1 == y2 - y1
            ):
                raise MediaError("Izberi kvadrat v mejah slike.")
            c.execute(
                "INSERT INTO profile_photos VALUES (?,?,?,?,?,?,?) ON "
                "CONFLICT(tree_id,person_id) DO UPDATE SET "
                "media_id=excluded.media_id,x1=excluded.x1,x2=excluded.x2,y1=excluded.y1,y2=excluded.y2",
                (tree_id, person_id, media_id, x1, x2, y1, y2),
            )
            return True, {"media_id": media_id, "x1": x1, "x2": x2, "y1": y1, "y2": y2}

    def profile_image(self, tree_id: int, person_id: int, thumb: bool) -> bytes:
        profile = self.profiles(tree_id).get(person_id)
        if profile is None:
            raise MediaError("Profilna slika ni na voljo.")
        item = self.item(tree_id, cast(str, profile["media_id"]))
        if item is None:
            raise MediaError("Slike ni mogoče najti.")
        cache_key = hashlib.sha256(
            json.dumps([profile, item["path"]], sort_keys=True).encode()
        ).hexdigest()
        cache = self.media_root / "cache" / str(tree_id) / (cache_key + ".jpg")
        if thumb:
            with suppress(FileNotFoundError):
                return cache.read_bytes()
        with Image.open(self.file_path(item)) as image:
            image = ImageOps.exif_transpose(image)
            image = image.crop(
                (
                    cast(int, profile["x1"]),
                    cast(int, profile["y1"]),
                    cast(int, profile["x2"]),
                    cast(int, profile["y2"]),
                )
            ).convert("RGB")
            if thumb:
                image = image.resize((160, 160), Image.Resampling.LANCZOS)  # pyright: ignore[reportUnknownMemberType]
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=90)
        data = buffer.getvalue()
        if thumb:
            with self._connection() as c:
                if not c.in_transaction:
                    c.execute("BEGIN IMMEDIATE")
                active = c.execute(
                    "SELECT 1 FROM media_items WHERE tree_id=? AND id=? "
                    "AND state='active' AND path=?",
                    (tree_id, item["id"], item["path"]),
                ).fetchone()
                if active:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    temporary = cache.with_suffix("." + uuid.uuid4().hex)
                    temporary.write_bytes(data)
                    temporary.replace(cache)
        return data
