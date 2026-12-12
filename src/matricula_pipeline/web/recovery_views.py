"""Deletion preview, page-scoped undo and per-tree backup/restore routes."""

import base64
import json
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
import zipfile
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import cast
from urllib.parse import quote
from zoneinfo import ZoneInfo

from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    render_template,
    request,
    send_file,
    url_for,
)
from flask.typing import ResponseReturnValue

from ..archives import digest, export_archive, prepare_archive, restore_archive
from ..media import MediaRepository
from ..normalization import MediaError, normalize
from ..recovery import (
    Row,
    State,
    apply_undo,
    changes,
    delete_person,
    person_effects,
    projected,
    scoped_current,
    snapshot,
    validate_state,
)
from ..restore_diff import restore_differences


def backup_filename(name: str, stamp: datetime, overwritten: bool = False) -> str:
    name = re.sub(r"[^\w.-]+", "-", name).strip(".-") or "drevo"
    suffix = "_povozena-verzija" if overwritten else ""
    return f"kopija-rodovnika_{name}_{stamp:%Y-%m-%d_%H-%M}{suffix}.zip"


def archive_warnings(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return cast(
            list[str], json.loads(archive.read("manifest.json")).get("warnings", [])
        )


def register_recovery(app: Flask, repository: MediaRepository) -> None:
    work_root = repository.media_root / ".restore"
    work_root.mkdir(exist_ok=True)
    for folder in work_root.iterdir():
        if folder.is_dir() and time.time() - folder.stat().st_mtime > 86400:
            shutil.rmtree(folder)

    def generation(tree_id: int) -> str:
        with repository.connection() as c:
            return repository.generation(c, tree_id)

    @app.context_processor
    def recovery_context() -> dict[str, object]:
        tree_id = (request.view_args or {}).get("tree_id")
        return (
            {"tree_generation": generation(tree_id)}
            if tree_id and repository.get_tree(tree_id)
            else {}
        )

    @app.before_request
    def begin_change() -> ResponseReturnValue | None:
        tree_id = (request.view_args or {}).get("tree_id")
        if not tree_id:
            return None
        if repository.get_tree(tree_id) is None:
            abort(404)
        if request.method not in {"POST", "PATCH", "DELETE"}:
            return None
        if request.endpoint == "restore_preview":
            request.max_content_length = 2 * 1024**3 + 32 * 1024**2
        if request.endpoint in {"restore_preview", "restore_tree"}:
            supplied = request.headers.get("X-Tree-Generation")
            if supplied is not None and supplied != generation(tree_id):
                return jsonify(
                    error="Drevo je bilo obnovljeno. Ponovno naloži stran.",
                    expired=True,
                ), 409
            return None
        scope = repository.edit_transaction()
        connection = scope.__enter__()
        g.recovery_scope = scope
        g.recovery_connection = connection
        g.recovery_tree = tree_id
        if repository.get_tree(tree_id) is None:
            abort(404)
        epoch = repository.generation(connection, tree_id)
        supplied = request.headers.get("X-Tree-Generation") or request.form.get(
            "_generation"
        )
        restored = connection.execute(
            "SELECT 1 FROM restored_trees WHERE tree_id=?", (tree_id,)
        ).fetchone()
        if supplied != epoch and (supplied is not None or restored):
            return jsonify(
                error="Drevo je bilo obnovljeno. Ponovno naloži stran.", expired=True
            ), 409
        g.recovery_before = snapshot(connection, tree_id)
        g.recovery_epoch = epoch
        return None

    @app.after_request
    def finish_change(response: Response) -> Response:
        if not hasattr(g, "recovery_scope"):
            return response
        c = cast(sqlite3.Connection, g.recovery_connection)
        change = None
        try:
            if response.status_code >= 400:
                c.rollback()
            elif hasattr(g, "recovery_before") and repository.get_tree(g.recovery_tree):
                change = changes(
                    g.recovery_before, snapshot(c, g.recovery_tree), g.recovery_epoch
                )
            if (
                response.is_json
                and change
                and change["rows"]
                and request.endpoint not in {"undo_change", "media_empty"}
            ):
                data = response.get_json()
                if isinstance(data, dict):
                    data["change"] = change
                    response.set_data(app.json.dumps(data))
            elif request.headers.get("X-Workspace") == "1" and response.status_code in {
                302,
                303,
            }:
                response = jsonify(
                    location=response.headers["Location"],
                    change=None if request.endpoint == "media_empty" else change,
                )
            scope = g.pop("recovery_scope")
            scope.__exit__(None, None, None)
        except BaseException as error:
            c.rollback()
            scope = g.pop("recovery_scope", None)
            if scope:
                scope.__exit__(type(error), error, error.__traceback__)
            raise
        return response

    @app.teardown_request
    def end_failed_change(error: BaseException | None) -> None:
        scope = g.pop("recovery_scope", None)
        if scope:
            g.recovery_connection.rollback()
            scope.__exit__(
                type(error) if error else None,
                error,
                error.__traceback__ if error else None,
            )

    @app.get("/trees/<int:tree_id>/generation")
    def tree_generation(tree_id: int) -> ResponseReturnValue:
        if repository.get_tree(tree_id) is None:
            abort(404)
        return jsonify(generation=generation(tree_id))

    @app.get("/trees/<int:tree_id>/change-base")
    def change_base(tree_id: int) -> ResponseReturnValue:
        if repository.get_tree(tree_id) is None:
            abort(404)
        with repository.edit_transaction() as c:
            replacement = request.args.get("replace")
            previous_file = None
            if replacement:
                item = repository.item(tree_id, replacement)
                if item:
                    previous_file = {
                        "path": item["path"],
                        "content": base64.b64encode(
                            repository.file_path(item).read_bytes()
                        ).decode(),
                    }
            return jsonify(
                state=snapshot(c, tree_id),
                generation=generation(tree_id),
                previous_file=previous_file,
            )

    @app.post("/trees/<int:tree_id>/upload-change")
    def upload_change(tree_id: int) -> ResponseReturnValue:
        data = cast(Row, request.get_json())
        if data.get("generation") != generation(tree_id):
            return jsonify(error="Drevo je bilo obnovljeno.", expired=True), 409
        before = cast(State, data["state"])
        media_id = data["media_id"]
        with repository.connection() as c:
            after = snapshot(c, tree_id)
        change = changes(before, after, generation(tree_id))
        previous_file = data.get("previous_file")

        def belongs(row: Row) -> bool:
            if row["table"] == "sources" and previous_file:
                return bool(
                    row["before"]
                    and row["before"].get("crop_path") == previous_file["path"]
                )
            if row["table"] not in {"media_items", "media_links", "profile_photos"}:
                return False
            return any(
                value
                and (
                    value.get("media_id") == media_id
                    or (row["table"] == "media_items" and value.get("id") == media_id)
                )
                for value in (row["before"], row["after"])
            )

        change["rows"] = [row for row in change["rows"] if belongs(row)]
        previous_file = data.get("previous_file")
        if previous_file:
            change["previous_file"] = previous_file
        return jsonify(change=change)

    @app.route(
        "/trees/<int:tree_id>/people/<int:person_id>/delete", methods=["GET", "POST"]
    )
    def person_delete(tree_id: int, person_id: int) -> ResponseReturnValue:
        if repository.get_person(tree_id, person_id) is None:
            abort(404)
        with repository.connection() as c:
            effects = person_effects(c, tree_id, person_id)
            if request.method == "GET":
                return jsonify(effects)
            data = cast(Row, request.get_json())
            if data.get("confirm") is not True:
                raise MediaError("Potrdi brisanje osebe.")
            if data.get("expected") != effects["snapshot"]:
                return jsonify(
                    error="Podatki so se spremenili. Ponovno preglej posledice.",
                    current=effects,
                ), 409
            delete_person(c, tree_id, person_id)
        return jsonify(
            saved=True, location=url_for("family_graph", tree_id=tree_id, mode="edit")
        )

    @app.route(
        "/trees/<int:tree_id>/people/<int:person_id>/events/<int:event_id>/delete",
        methods=["GET", "POST"],
    )
    def event_delete(
        tree_id: int, person_id: int, event_id: int
    ) -> ResponseReturnValue:
        event = repository.get_event(tree_id, person_id, event_id)
        if event is None:
            abort(404)
        with repository.connection() as c:
            state = snapshot(c, tree_id)
            effects = {
                "event": next(
                    row for row in state["person_events"] if row["id"] == event_id
                ),
                "citations": [
                    row for row in state["citations"] if row["event_id"] == event_id
                ],
            }
            if request.method == "GET":
                return jsonify(effects)
            data = cast(Row, request.get_json())
            if data.get("confirm") is not True:
                raise MediaError("Potrdi brisanje dogodka.")
            if data.get("expected") != effects:
                return jsonify(
                    error="Dogodek se je spremenil. Ponovno preglej posledice."
                ), 409
            c.execute(
                "DELETE FROM citations WHERE tree_id=? AND event_id=?",
                (tree_id, event_id),
            )
            c.execute(
                "DELETE FROM person_events WHERE tree_id=? AND person_id=? AND id=?",
                (tree_id, person_id, event_id),
            )
        return jsonify(
            saved=True,
            location=url_for(
                "family_graph", tree_id=tree_id, focus=person_id, mode="edit"
            ),
        )

    @app.post("/trees/<int:tree_id>/undo")
    def undo_change(tree_id: int) -> ResponseReturnValue:
        data = cast(Row, request.get_json())
        change = cast(Row, data.get("change", {}))
        if change.get("generation") != generation(tree_id):
            return jsonify(
                error="Drevo je bilo obnovljeno. Zgodovina ni več veljavna.",
                expired=True,
            ), 409
        with repository.connection() as c:
            current = scoped_current(c, tree_id, change)
            view = projected(current, change)
            if any(
                r["table"] == "people" and r["before"] is None for r in change["rows"]
            ):
                raise MediaError("Dodajanja osebe ni mogoče razveljaviti.")
            proposed = projected([r["before"] for r in change["rows"]], change)
            if any(
                item["after"] is None and actual is not None
                for item, actual in zip(change["rows"], current, strict=True)
            ):
                return jsonify(
                    error=(
                        "Povezava ali zapis je zaseden. Pred "
                        "povrnitvijo ga ročno odstrani."
                    ),
                    current=view,
                    structural=True,
                ), 409
            references = {
                "first_id",
                "second_id",
                "parent_id",
                "child_id",
                "person_id",
                "target_id",
            }
            for item, actual in zip(change["rows"], current, strict=True):
                if (
                    actual
                    and item["after"]
                    and item["before"]
                    and any(
                        key in references
                        and actual.get(key)
                        not in (item["after"].get(key), item["before"].get(key))
                        for key in item["columns"]
                    )
                ):
                    return jsonify(
                        error=(
                            "Povezava je zasedena. Pred povrnitvijo jo ročno odstrani."
                        ),
                        current=view,
                        structural=True,
                    ), 409
            if data.get("confirm") is not True:
                return jsonify(current=view, proposed=proposed)
            c.execute("SAVEPOINT undo_attempt")
            try:
                previous_file = change.get("previous_file")
                if previous_file:
                    target = (repository.media_root / previous_file["path"]).resolve()
                    if not target.is_relative_to(
                        (repository.media_root / str(tree_id)).resolve()
                    ):
                        raise MediaError("Neveljavna pot prejšnje datoteke.")
                    if not target.exists():
                        content = base64.b64decode(
                            previous_file["content"], validate=True
                        )
                        with tempfile.TemporaryDirectory() as folder:
                            source = Path(folder) / "input"
                            source.write_bytes(content)
                            prepared = normalize(source, Path(folder), 7200)
                            if prepared.path.read_bytes() != content:
                                raise MediaError(
                                    "Prejšnja datoteka ni v končnem formatu."
                                )
                        target.parent.mkdir(exist_ok=True)
                        target.write_bytes(content)
                apply_undo(c, tree_id, change)
                required_files = {
                    str(item["before"]["id"])
                    for item in change["rows"]
                    if item["table"] == "media_items"
                    and item["before"] is not None
                    and (
                        item["after"] is None
                        or "path" in item["columns"]
                        or (
                            "state" in item["columns"]
                            and item["before"]["state"] == "active"
                        )
                    )
                }
                validate_state(c, tree_id, repository, required_files=required_files)
            except (sqlite3.IntegrityError, ValueError, TypeError, KeyError) as error:
                c.execute("ROLLBACK TO undo_attempt")
                c.execute("RELEASE undo_attempt")
                return jsonify(
                    error=(
                        str(error)
                        if isinstance(error, MediaError)
                        else "Povrnitev ni mogoča. Najprej ročno odstrani "
                        "zasedeno povezavo ali preveri manjkajoče povezane zapise."
                    ),
                    current=view,
                    proposed=proposed,
                    structural=True,
                ), 409
            c.execute("RELEASE undo_attempt")
        return jsonify(saved=True)

    @app.get("/trees/<int:tree_id>/backup")
    def tree_backup(tree_id: int) -> ResponseReturnValue:
        tree = repository.get_tree(tree_id)
        if tree is None:
            abort(404)
        import io

        warnings: list[str] = []
        content = export_archive(repository, tree_id, warnings=warnings)
        filename = backup_filename(
            tree.name, datetime.now(ZoneInfo("Europe/Ljubljana"))
        )
        response = send_file(
            io.BytesIO(content),
            mimetype="application/zip",
            as_attachment=True,
            download_name=filename,
        )
        response.headers["X-Backup-Filename"] = quote(filename)
        response.headers["X-Backup-Missing-Files"] = str(len(warnings))
        return response

    @app.get("/trees/<int:tree_id>/recovery")
    def recovery_page(tree_id: int) -> str:
        tree = repository.get_tree(tree_id)
        if tree is None:
            abort(404)
        return render_template("recovery.html", tree=tree)

    @app.post("/trees/<int:tree_id>/restore/preview")
    def restore_preview(tree_id: int) -> ResponseReturnValue:
        tree = repository.get_tree(tree_id)
        if tree is None:
            abort(404)
        if "file" not in request.files:
            raise MediaError("Izberi varnostno kopijo ZIP.")
        token = uuid.uuid4().hex
        work = work_root / token
        work.mkdir()
        try:
            archive = work / "backup.zip"
            request.files["file"].save(archive)
            state, files = prepare_archive(repository, tree_id, archive, work)
            with repository.edit_transaction() as c:
                current = snapshot(c, tree_id)
                differences = restore_differences(repository, current, state, files)
                expected = {
                    "generation": repository.generation(c, tree_id),
                    "digest": digest(current),
                }
            (work / "intent.json").write_text(
                json.dumps(
                    {
                        "tree_id": tree_id,
                        "expected": expected,
                        "before_media": {
                            item["id"]: item["path"] for item in current["media_items"]
                        },
                        "preview_media": {
                            item["id"]: {
                                "path": files[item["id"]].relative_to(work).as_posix(),
                                "mime": item["mime"],
                            }
                            for item in state["media_items"]
                        },
                    }
                )
            )
            for difference in differences:
                if difference["entity"] != "media":
                    continue
                media_id = difference["record_id"]
                for field in difference["fields"]:
                    if field["field"] != "path":
                        continue
                    for side, records in (
                        ("before", current["media_items"]),
                        ("after", state["media_items"]),
                    ):
                        if any(
                            item["id"] == media_id and item["kind"] == "image"
                            for item in records
                        ):
                            field[side + "_preview"] = url_for(
                                "restore_media_preview",
                                tree_id=tree_id,
                                token=token,
                                side=side,
                                media_id=media_id,
                            )
            counts = {
                "people": len(state["people"]),
                "connections": len(state["family_links"]) + len(state["marriages"]),
                "media": len(state["media_items"]),
            }
            return jsonify(
                token=token,
                expected=expected,
                counts=counts,
                tree=tree.name,
                differences=differences,
                warnings=archive_warnings(archive),
            )
        except OSError as error:
            shutil.rmtree(work, ignore_errors=True)
            raise MediaError(
                "Primerjave ali kopije ni mogoče pripraviti: " + str(error)
            ) from error
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise

    @app.get("/trees/<int:tree_id>/restore/<token>/preview/<side>/<media_id>")
    def restore_media_preview(
        tree_id: int, token: str, side: str, media_id: str
    ) -> ResponseReturnValue:
        if (
            len(token) != 32
            or any(ch not in "0123456789abcdef" for ch in token)
            or side not in {"before", "after"}
        ):
            abort(404)
        work = work_root / token
        if not (work / "intent.json").is_file():
            abort(404)
        info = json.loads((work / "intent.json").read_text())
        if info["tree_id"] != tree_id:
            abort(404)
        if side == "before":
            item = repository.item(tree_id, media_id)
            if item is None or item["kind"] != "image":
                abort(404)
            if item["path"] != info["before_media"].get(media_id):
                abort(409)
            path = repository.file_path(item)
            if not path.is_file():
                abort(404)
            return send_file(path, mimetype=str(item["mime"]))
        item = info["preview_media"].get(media_id)
        if not item or item["mime"] not in {"image/jpeg", "image/png"}:
            abort(404)
        return send_file(work / item["path"], mimetype=item["mime"])

    @app.post("/trees/<int:tree_id>/restore/cancel")
    def cancel_restore(tree_id: int) -> ResponseReturnValue:
        data = cast(Row, request.get_json())
        token = data.get("token")
        if (
            not isinstance(token, str)
            or len(token) != 32
            or not all(ch in "0123456789abcdef" for ch in token)
        ):
            raise MediaError("Neveljaven predogled.")
        work = work_root / token
        if (work / "overwritten.zip").is_file() and (
            work / "overwritten.json"
        ).is_file():
            exported = json.loads((work / "overwritten.json").read_text())
            if exported["tree_id"] != tree_id:
                abort(404)
            return jsonify(cancelled=False)
        if (work / "intent.json").is_file():
            intent = json.loads((work / "intent.json").read_text())
            if intent["tree_id"] != tree_id:
                abort(404)
            shutil.rmtree(work)
        return jsonify(cancelled=True)

    @app.get("/trees/<int:tree_id>/restore/<token>/overwritten-backup")
    def overwritten_backup(tree_id: int, token: str) -> ResponseReturnValue:
        if len(token) != 32 or any(ch not in "0123456789abcdef" for ch in token):
            abort(404)
        work = work_root / token
        if (
            not (work / "overwritten.json").is_file()
            or not (work / "overwritten.zip").is_file()
        ):
            abort(404)
        info = json.loads((work / "overwritten.json").read_text())
        if info["tree_id"] != tree_id:
            abort(404)
        return send_file(
            work / "overwritten.zip",
            mimetype="application/zip",
            as_attachment=True,
            download_name=info["filename"],
        )

    @app.post("/trees/<int:tree_id>/restore")
    def restore_tree(tree_id: int) -> ResponseReturnValue:
        if repository.get_tree(tree_id) is None:
            abort(404)
        data = cast(Row, request.get_json())
        token = data.get("token")
        if (
            not isinstance(token, str)
            or len(token) != 32
            or any(ch not in "0123456789abcdef" for ch in token)
        ):
            raise MediaError("Ponovno izberi kopijo za obnovitev.")
        work = work_root / token
        if not (work / "intent.json").is_file():
            raise MediaError("Predogled ni več na voljo. Ponovno izberi kopijo.")
        intent = json.loads((work / "intent.json").read_text())
        if (
            intent["tree_id"] != tree_id
            or data.get("confirm") is not True
            or data.get("expected") != intent["expected"]
        ):
            raise MediaError("Potrdi obnovitev trenutno izbranega drevesa.")
        validation = work / ("confirm-" + uuid.uuid4().hex)
        validation.mkdir()
        state, files = prepare_archive(
            repository, tree_id, work / "backup.zip", validation
        )
        stamp = datetime.now(ZoneInfo("Europe/Ljubljana"))
        tree = repository.get_tree(tree_id)
        assert tree is not None
        filename = backup_filename(tree.name, stamp, overwritten=True)
        export_info: Row = {
            "kind": "overwritten-version",
            "created_at": stamp.isoformat(),
            "label": "STARA POVOŽENA RAZLIČICA",
            "tree_id": tree_id,
            "filename": filename,
        }
        try:
            epoch = restore_archive(
                repository,
                tree_id,
                state,
                files,
                intent["expected"],
                work / "overwritten.zip",
                export_info,
            )
            if epoch is None:
                return jsonify(
                    error="Drevo se je spremenilo. Ponovno preglej kopijo."
                ), 409
            for child in work.iterdir():
                if child.name in {"overwritten.zip", "overwritten.json"}:
                    continue
                with suppress(OSError):
                    if child.is_dir():
                        shutil.rmtree(child)
                    else:
                        child.unlink()
        except (sqlite3.IntegrityError, ValueError, OSError) as error:
            raise MediaError("Kopije ni mogoče obnoviti: " + str(error)) from error
        return jsonify(
            saved=True,
            generation=epoch,
            overwritten_backup_url=url_for(
                "overwritten_backup", tree_id=tree_id, token=token
            ),
            overwritten_filename=filename,
            overwritten_at=stamp.isoformat(),
            warnings=archive_warnings(work / "overwritten.zip"),
            location=url_for("family_graph", tree_id=tree_id),
        )
