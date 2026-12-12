"""T11–T15: deletion, scoped undo, portable backups and generation isolation."""

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from matricula_pipeline import create_app


def test_person_delete_preserves_spouse_and_one_step_restore(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    for name in ("Ana", "Boris"):
        client.post(
            "/trees/1/people",
            data={"given_name": name, "sex": "female", "birth_date_year": "1880"},
        )
    client.post(
        "/trees/1/family",
        data={
            "action": "marriage",
            "first_id": "1",
            "second_id": "2",
            "date_year": "1900",
        },
    )
    preview = client.get("/trees/1/people/1/delete").get_json()
    assert preview["person"]["given_name"] == "Ana"
    assert len(preview["events"]) == 1
    assert len(preview["marriages"]) == 1
    deleted = client.post(
        "/trees/1/people/1/delete",
        json={"expected": preview["snapshot"], "confirm": True},
    )
    assert deleted.status_code == 200
    change = deleted.get_json()["change"]
    assert client.get("/trees/1/people/1").status_code == 404
    assert client.get("/trees/1/people/2").status_code == 200
    assert client.get("/trees/1/graph?focus=2").status_code == 200
    undo = client.post("/trees/1/undo", json={"change": change, "confirm": True})
    assert undo.status_code == 200
    assert client.get("/trees/1/people/1").status_code == 200


def test_field_undo_restores_old_value_and_preserves_unrelated_changes(
    tmp_path: Path,
) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    response = client.patch(
        "/trees/1/people/1/fields",
        json={"field": "surname", "expected": "", "value": "Novak"},
    )
    change = response.get_json()["change"]
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "", "value": "Učiteljica"},
    )
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "surname", "expected": "Novak", "value": "Zupan"},
    )
    restored = client.post("/trees/1/undo", json={"change": change, "confirm": True})
    assert restored.status_code == 200
    from matricula_pipeline.media import MediaRepository

    person = MediaRepository(tmp_path / "tree.db").get_person(1, 1)
    assert person and person.surname == "" and person.occupation == "Učiteljica"


def test_backup_restore_is_scoped_and_invalidates_old_writes(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    for name in ("Prvo", "Drugo"):
        client.post("/trees", data={"name": name})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    client.post("/trees/2/people", data={"given_name": "Boris", "sex": "male"})
    epoch = client.get("/trees/1/generation").get_json()["generation"]
    archive = client.get("/trees/1/backup")
    assert archive.status_code == 200
    with zipfile.ZipFile(io.BytesIO(archive.data)) as packed:
        assert "manifest.json" in packed.namelist()
        assert not any(".work" in name for name in packed.namelist())
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "given_name", "expected": "Ana", "value": "Anica"},
    )
    preview = client.post(
        "/trees/1/restore/preview",
        data={"file": (io.BytesIO(archive.data), "backup.zip")},
    )
    assert preview.status_code == 200
    data = preview.get_json()
    restored = client.post(
        "/trees/1/restore",
        json={"token": data["token"], "expected": data["expected"], "confirm": True},
    )
    assert restored.status_code == 200
    assert client.get("/trees/1/generation").get_json()["generation"] != epoch
    stale = client.patch(
        "/trees/1/people/1/fields",
        headers={"X-Tree-Generation": epoch},
        json={"field": "given_name", "expected": "Ana", "value": "Napačno"},
    )
    assert stale.status_code == 409
    assert "Boris" in client.get("/trees/2").get_data(as_text=True)
    assert "Anica" not in client.get("/trees/1").get_data(as_text=True)
    bad = client.post(
        "/trees/1/restore/preview", data={"file": (io.BytesIO(b"invalid"), "bad.zip")}
    )
    assert bad.status_code == 400


def test_backup_excludes_trash_preserves_active_profile_and_cancels_old_job(
    tmp_path: Path,
) -> None:
    import json
    import time

    from PIL import Image

    from matricula_pipeline.media import MediaRepository
    from matricula_pipeline.normalization import PreparedMedia

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post(
        "/trees/1/people",
        data={
            "given_name": "Ana",
            "sex": "female",
            "occupation": "Učiteljica",
            "birth_date_year": "1880",
            "birth_place": "Poljane",
        },
    )
    client.post("/trees", data={"name": "Drugo"})
    client.post("/trees/2/people", data={"given_name": "Boris", "sex": "male"})
    client.post(
        "/trees/1/people",
        data={"given_name": "Cene", "sex": "male", "birth_date_year": "1910"},
    )
    assert (
        client.post(
            "/trees/1/family",
            data={
                "action": "relationship",
                "parent_id": "1",
                "child_id": "2",
                "kind": "biological",
            },
        ).status_code
        == 303
    )
    assert (
        client.post(
            "/trees/1/family",
            data={
                "action": "source",
                "kind": "baptism",
                "title": "Krstna knjiga",
                "parish": "Poljane",
                "book": "Krsti 1880",
                "page": "12",
                "person_ids": "1",
            },
        ).status_code
        == 303
    )
    patch = client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "Učiteljica", "value": "Vezilja"},
    )
    change = patch.get_json()["change"]
    assert (
        client.patch(
            "/trees/1/people/1/fields",
            json={"field": "occupation", "expected": "Učiteljica", "value": "Drugo"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/trees/1/undo", json={"change": change, "confirm": True}
        ).status_code
        == 200
    )
    other_before = client.get("/trees/2/backup").data
    image = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(image, "JPEG")
    response = client.post(
        "/trees/1/media/uploads",
        data={
            "file": (io.BytesIO(image.getvalue()), "photo.jpg"),
            "person_ids": "1",
            "source_id": "1",
        },
    )
    job: dict[str, Any] = {}
    for _ in range(300):
        job = client.get(response.headers["Location"]).get_json()
        if job["status"] == "ready":
            break
        time.sleep(0.02)
    media_id = job["media_id"]
    assert (
        client.post(
            "/trees/1/people/1/profile",
            json={
                "media_id": media_id,
                "x1": 0,
                "x2": 20,
                "y1": 0,
                "y2": 20,
                "expected": None,
            },
        ).status_code
        == 200
    )
    repository = MediaRepository(tmp_path / "tree.db")
    repository.initialize_family()
    repository.initialize_media()
    archive = client.get("/trees/1/backup").data
    repository.transition(1, media_id, "active", "trash")
    trash_archive = client.get("/trees/1/backup")
    assert trash_archive.headers["X-Backup-Missing-Files"] == "0"
    with zipfile.ZipFile(io.BytesIO(trash_archive.data)) as packed:
        trash_manifest = json.loads(packed.read("manifest.json"))
        for table in ("media_items", "media_links", "profile_photos"):
            assert trash_manifest["tables"][table] == []
            assert trash_manifest["unavailable"][table] == []
        assert trash_manifest["files"] == []
        assert not any(name.startswith("files/") for name in packed.namelist())
    trash_preview = client.post(
        "/trees/1/restore/preview",
        data={"file": (io.BytesIO(trash_archive.data), "backup.zip")},
    ).get_json()
    assert trash_preview["differences"] == []
    assert trash_preview["warnings"] == []
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        manifest = json.loads(zipped.read("manifest.json"))
        assert manifest["tables"]["media_items"][0]["state"] == "active"
        assert manifest["tables"]["profile_photos"][0]["x2"] == 20
        assert not any(name.endswith((".heic", ".mov")) for name in zipped.namelist())
    repository.begin_upload(1, "old-job", {"links": []})
    preview = client.post(
        "/trees/1/restore/preview", data={"file": (io.BytesIO(archive), "backup.zip")}
    ).get_json()
    assert preview["differences"]
    for side in ("before", "after"):
        image_preview = client.get(
            f"/trees/1/restore/{preview['token']}/preview/{side}/{media_id}"
        )
        assert (
            image_preview.status_code == 200 and image_preview.mimetype == "image/jpeg"
        )
    assert (
        client.get(
            f"/trees/2/restore/{preview['token']}/preview/after/{media_id}"
        ).status_code
        == 404
    )

    assert (
        client.post("/trees/1/restore", json={**preview, "confirm": True}).status_code
        == 200
    )
    with (
        zipfile.ZipFile(io.BytesIO(other_before)) as left,
        zipfile.ZipFile(io.BytesIO(client.get("/trees/2/backup").data)) as right,
    ):
        assert left.read("manifest.json") == right.read("manifest.json")
    restored_person = repository.get_person(1, 1)
    assert restored_person and restored_person.occupation == "Učiteljica"
    assert repository.links(1)[0].child_id == 2
    assert repository.sources(1)[0].kind == "baptism"
    assert not repository.items(1, "trash")
    assert repository.profiles(1)
    assert repository.profile_selections(1)[1]["x2"] == 20
    old = tmp_path / "old.jpg"
    old.write_bytes(image.getvalue())
    assert (
        repository.publish("old-job", PreparedMedia(old, "image", "image/jpeg", 40, 30))
        is None
    )
    assert client.get("/trees/1/people/1/profile/image?size=full").status_code == 200


def test_invalid_backup_and_stale_preview_leave_current_data(tmp_path: Path) -> None:
    import json

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    archive = client.get("/trees/1/backup").data
    preview = client.post(
        "/trees/1/restore/preview", data={"file": (io.BytesIO(archive), "backup.zip")}
    ).get_json()
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "", "value": "Učiteljica"},
    )
    assert (
        client.post("/trees/1/restore", json={**preview, "confirm": True}).status_code
        == 409
    )
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        manifest = json.loads(zipped.read("manifest.json"))
    manifest["tables"]["family_links"] = [
        {"tree_id": 1, "parent_id": 1, "child_id": 999, "kind": "biological"}
    ]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as zipped:
        zipped.writestr("manifest.json", json.dumps(manifest))
    response = client.post(
        "/trees/1/restore/preview",
        data={"file": (io.BytesIO(output.getvalue()), "bad.zip")},
    )
    assert response.status_code == 400
    assert "Učiteljica" in client.get("/trees/1").get_data(as_text=True)


def test_repeated_undo_uses_values_and_not_record_versions(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    history: list[dict[str, Any]] = []
    before = ""
    for value in ("Novak", "Zupan", "Kovač"):
        response = client.patch(
            "/trees/1/people/1/fields",
            json={"field": "surname", "expected": before, "value": value},
        )
        history.append(response.get_json()["change"])
        before = value
    for change in reversed(history):
        assert (
            client.post(
                "/trees/1/undo", json={"change": change, "confirm": True}
            ).status_code
            == 200
        )


def test_stale_deletion_preview_and_missing_relative_do_not_partly_restore(
    tmp_path: Path,
) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    for name in ("Ana", "Boris"):
        client.post("/trees/1/people", data={"given_name": name, "sex": "female"})
    client.post(
        "/trees/1/family",
        data={"action": "marriage", "first_id": "1", "second_id": "2"},
    )
    preview = client.get("/trees/1/people/1/delete").get_json()
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "", "value": "Učiteljica"},
    )
    assert (
        client.post(
            "/trees/1/people/1/delete",
            json={"expected": preview["snapshot"], "confirm": True},
        ).status_code
        == 409
    )
    preview = client.get("/trees/1/people/1/delete").get_json()
    response = client.post(
        "/trees/1/people/1/delete",
        json={"expected": preview["snapshot"], "confirm": True},
    )
    change = response.get_json()["change"]
    other = client.get("/trees/1/people/2/delete").get_json()
    assert (
        client.post(
            "/trees/1/people/2/delete",
            json={"expected": other["snapshot"], "confirm": True},
        ).status_code
        == 200
    )
    conflict = client.post("/trees/1/undo", json={"change": change, "confirm": True})
    assert conflict.status_code == 409
    failed = client.post(
        "/trees/1/undo",
        json={
            "change": change,
            "expected": conflict.get_json()["current"],
            "confirm": True,
        },
    )
    assert failed.status_code == 409
    assert failed.get_json()["structural"]
    assert client.get("/trees/1/people/1").status_code == 404
    assert client.get("/trees/1/people/2").status_code == 404


def test_restore_database_failure_keeps_original_tree(tmp_path: Path) -> None:
    import sqlite3

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    archive = client.get("/trees/1/backup").data
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "", "value": "Učiteljica"},
    )
    preview = client.post(
        "/trees/1/restore/preview", data={"file": (io.BytesIO(archive), "backup.zip")}
    ).get_json()
    with sqlite3.connect(tmp_path / "tree.db") as connection:
        connection.execute(
            "CREATE TRIGGER reject_restore BEFORE INSERT ON people "
            "BEGIN SELECT RAISE(ABORT, 'test failure'); END"
        )
    response = client.post("/trees/1/restore", json={**preview, "confirm": True})
    assert response.status_code == 400
    assert "Učiteljica" in client.get("/trees/1").get_data(as_text=True)


def test_event_deletion_can_be_undone_but_person_creation_cannot(
    tmp_path: Path,
) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    created = client.post(
        "/trees/1/people",
        headers={"X-Workspace": "1"},
        data={
            "given_name": "Ana",
            "sex": "female",
            "birth_date_year": "1880",
            "death_date_year": "1940",
        },
    ).get_json()
    assert created["change"]["rows"]
    preview = client.get("/trees/1/people/1/events/1/delete").get_json()
    deleted = client.post(
        "/trees/1/people/1/events/1/delete", json={"expected": preview, "confirm": True}
    )
    assert deleted.status_code == 200
    assert (
        client.post(
            "/trees/1/undo",
            json={"change": deleted.get_json()["change"], "confirm": True},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/trees/1/undo", json={"change": created["change"], "confirm": True}
        ).status_code
        == 400
    )
    assert client.get("/trees/1/people/1").status_code == 200


def test_image_replacement_undo_retains_old_file_only_in_client_receipt(
    tmp_path: Path,
) -> None:
    import time

    from PIL import Image

    from matricula_pipeline.media import MediaRepository

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    media_id = ""
    before = None
    old_bytes = b""
    for color in ("red", "blue"):
        image = io.BytesIO()
        Image.new("RGB", (40, 30), color).save(image, "JPEG")
        data: dict[str, Any] = {
            "file": (io.BytesIO(image.getvalue()), "photo.jpg"),
            "person_ids": "1",
        }
        if media_id:
            before = client.get(f"/trees/1/change-base?replace={media_id}").get_json()
            data.update(replace_id=media_id, expected_version="1")
        else:
            old_bytes = image.getvalue()
        response = client.post("/trees/1/media/uploads", data=data)
        job: dict[str, Any] = {}
        for _ in range(300):
            job = client.get(response.headers["Location"]).get_json()
            if job["status"] == "ready":
                break
            time.sleep(0.02)
        assert job["status"] == "ready"
        media_id = job["media_id"]
    assert before
    response = client.post(
        "/trees/1/upload-change", json={**before, "media_id": media_id}
    )
    change = response.get_json()["change"]
    assert "previous_file" in change
    assert (
        client.post(
            "/trees/1/undo", json={"change": change, "confirm": True}
        ).status_code
        == 200
    )
    assert client.get(f"/trees/1/media/{media_id}/file").data == old_bytes
    repository = MediaRepository(tmp_path / "tree.db")
    repository.initialize_family()
    repository.initialize_media()
    item = repository.item(1, media_id)
    assert item
    response = client.post(
        f"/trees/1/media/{media_id}/trash",
        data={"confirm": "yes", "expected": "active"},
        headers={"Accept": "application/json"},
    )
    trash_change = response.get_json()["change"]
    assert repository.empty_trash(1)
    conflict = client.post(
        "/trees/1/undo", json={"change": trash_change, "confirm": True}
    )
    assert conflict.status_code == 409
    impossible = client.post(
        "/trees/1/undo",
        json={
            "change": trash_change,
            "expected": conflict.get_json()["current"],
            "confirm": True,
        },
    )
    assert impossible.status_code == 409
    assert "trajno odstranjena" in impossible.get_json()["error"]


def test_existing_two_partner_marriage_schema_migrates_without_losing_citations(
    tmp_path: Path,
) -> None:
    import sqlite3

    database = tmp_path / "tree.db"
    client = create_app(database).test_client()
    client.post("/trees", data={"name": "Prvo"})
    for name in ("Ana", "Boris"):
        client.post("/trees/1/people", data={"given_name": name, "sex": "female"})
    client.post(
        "/trees/1/family",
        data={"action": "marriage", "first_id": "1", "second_id": "2"},
    )
    client.post(
        "/trees/1/family",
        data={"action": "source", "kind": "other", "title": "Album", "person_ids": "2"},
    )
    with sqlite3.connect(database) as connection:
        connection.execute("INSERT INTO citations VALUES (1,1,2,'',NULL,1)")

        connection.executescript("""
            PRAGMA foreign_keys=OFF;
            CREATE TABLE old_marriages (
                tree_id INTEGER NOT NULL,id INTEGER NOT NULL,
                first_id INTEGER NOT NULL,second_id INTEGER NOT NULL,
                date_json TEXT,place TEXT NOT NULL,description TEXT NOT NULL,
                divorced INTEGER NOT NULL DEFAULT 0,divorce_date_json TEXT,
                PRIMARY KEY(tree_id,id),
                FOREIGN KEY(tree_id,first_id) REFERENCES people(tree_id,id),
                FOREIGN KEY(tree_id,second_id) REFERENCES people(tree_id,id));
            INSERT INTO old_marriages SELECT * FROM marriages;
            DROP TABLE marriages;
            ALTER TABLE old_marriages RENAME TO marriages;
        """)
    restarted = create_app(database).test_client()
    preview = restarted.get("/trees/1/people/1/delete").get_json()
    response = restarted.post(
        "/trees/1/people/1/delete",
        json={"expected": preview["snapshot"], "confirm": True},
    )
    assert response.status_code == 200
    assert restarted.get("/trees/1/graph?focus=2&marriage=1").status_code == 200
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_change_receipts_identify_person_and_event_and_allow_selected_undo(
    tmp_path: Path,
) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post(
        "/trees/1/people",
        data={
            "given_name": "Ana",
            "surname": "Novak",
            "sex": "female",
            "birth_date_year": "1880",
        },
    )
    first = client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "", "value": "Učiteljica"},
    ).get_json()["change"]
    second = client.patch(
        "/trees/1/people/1/events/1/fields",
        json={"field": "place", "expected": "", "value": "Poljane"},
    ).get_json()["change"]
    assert first["rows"][0]["context"]["person_name"] == "Ana Novak"
    assert second["rows"][0]["context"]["person_name"] == "Ana Novak"
    assert second["rows"][0]["context"]["event_label"] == "Rojstvo"
    assert second["rows"][0]["context"]["event_id"] == 1
    assert (
        client.post(
            "/trees/1/undo", json={"change": first, "confirm": True}
        ).status_code
        == 200
    )
    view = client.get("/trees/1/graph?focus=1").get_data(as_text=True)
    assert "Poljane" in view and "Učiteljica" not in view
    assert (
        client.post(
            "/trees/1/undo", json={"change": second, "confirm": True}
        ).status_code
        == 200
    )


def test_undo_ignores_manual_merge_values_and_restores_original(tmp_path: Path) -> None:
    from matricula_pipeline.media import MediaRepository

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    change = client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "", "value": "Učiteljica"},
    ).get_json()["change"]
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "Učiteljica", "value": "Šivilja"},
    )
    saved = client.post(
        "/trees/1/undo",
        json={
            "change": change,
            "proposed": [{"occupation": "Vezilja"}],
            "confirm": True,
        },
    )
    assert saved.status_code == 200
    person = MediaRepository(tmp_path / "tree.db").get_person(1, 1)
    assert person and person.occupation == ""


def test_undo_uses_date_meaning_not_json_key_order(tmp_path: Path) -> None:
    import json

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post(
        "/trees/1/people",
        data={"given_name": "Ana", "sex": "female", "birth_date_year": "1880"},
    )
    old = {
        "qualifier": "exact",
        "start": {"year": 1880, "month": None, "day": None},
        "end": None,
    }
    new = {
        "qualifier": "exact",
        "start": {"year": 1890, "month": None, "day": None},
        "end": None,
    }
    endpoint = "/trees/1/people/1/events/1/fields"
    change = client.patch(
        endpoint, json={"field": "date", "expected": old, "value": new}
    ).get_json()["change"]
    redundant = client.patch(
        endpoint,
        data=json.dumps({"field": "date", "expected": new, "value": new}),
        content_type="application/json",
    )
    assert redundant.status_code == 200 and "change" not in redundant.get_json()
    assert (
        client.post(
            "/trees/1/undo", json={"change": change, "confirm": True}
        ).status_code
        == 200
    )


def test_selected_field_undo_cannot_recreate_a_deleted_record(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    change = client.patch(
        "/trees/1/people/1/fields",
        json={"field": "surname", "expected": "", "value": "Novak"},
    ).get_json()["change"]
    preview = client.get("/trees/1/people/1/delete").get_json()
    client.post(
        "/trees/1/people/1/delete",
        json={"expected": preview["snapshot"], "confirm": True},
    )
    conflict = client.post("/trees/1/undo", json={"change": change, "confirm": True})
    assert conflict.status_code == 409
    result = client.post(
        "/trees/1/undo",
        json={
            "change": change,
            "expected": conflict.get_json()["current"],
            "confirm": True,
        },
    )
    assert result.status_code == 409 and result.get_json()["structural"]
    assert client.get("/trees/1/people/1").status_code == 404


def test_restore_preview_lists_added_removed_and_changed_people_and_events(
    tmp_path: Path,
) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    for name in ("Ana", "Boris"):
        client.post(
            "/trees/1/people",
            data={"given_name": name, "sex": "female", "birth_date_year": "1880"},
        )
    archive = client.get("/trees/1/backup").data
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "occupation", "expected": "", "value": "Učiteljica"},
    )
    client.patch(
        "/trees/1/people/1/events/1/fields",
        json={"field": "place", "expected": "", "value": "Poljane"},
    )
    client.post("/trees/1/people", data={"given_name": "Cene", "sex": "male"})
    person = client.get("/trees/1/people/2/delete").get_json()
    client.post(
        "/trees/1/people/2/delete",
        json={"expected": person["snapshot"], "confirm": True},
    )

    response = client.post(
        "/trees/1/restore/preview", data={"file": (io.BytesIO(archive), "backup.zip")}
    )
    assert response.status_code == 200
    differences = response.get_json()["differences"]
    assert differences
    assert any(
        item["entity"] == "person"
        and item["status"] == "changed"
        and "Ana" in item["label"]
        for item in differences
    )
    assert any(
        item["entity"] == "event" and "Rojstvo" in item["label"] for item in differences
    )
    assert any(
        field["before"] == "Učiteljica" and field["after"] == ""
        for item in differences
        for field in item["fields"]
    )

    assert any(
        item["entity"] == "person"
        and item["status"] == "added"
        and "Boris" in item["label"]
        for item in differences
    )
    assert any(
        item["entity"] == "person"
        and item["status"] == "removed"
        and "Cene" in item["label"]
        for item in differences
    )


def test_restore_exports_exact_overwritten_version_with_date_and_label(
    tmp_path: Path,
) -> None:
    import json

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    import re
    from urllib.parse import unquote

    backup = client.get("/trees/1/backup")
    filename = unquote(backup.headers["X-Backup-Filename"])
    assert re.fullmatch(
        r"kopija-rodovnika_Prvo_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}\.zip", filename
    )
    assert filename in backup.headers["Content-Disposition"]
    archive = backup.data
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "given_name", "expected": "Ana", "value": "Anica"},
    )
    preview = client.post(
        "/trees/1/restore/preview", data={"file": (io.BytesIO(archive), "backup.zip")}
    ).get_json()
    response = client.post("/trees/1/restore", json={**preview, "confirm": True})
    assert response.status_code == 200
    restored = response.get_json()
    from datetime import datetime
    from zoneinfo import ZoneInfo

    stamp = datetime.fromisoformat(restored["overwritten_at"]).astimezone(
        ZoneInfo("Europe/Ljubljana")
    )
    assert (
        restored["overwritten_filename"]
        == f"kopija-rodovnika_Prvo_{stamp:%Y-%m-%d_%H-%M}_povozena-verzija.zip"
    )
    old = client.get(restored["overwritten_backup_url"])
    assert old.status_code == 200 and old.mimetype == "application/zip"
    with zipfile.ZipFile(io.BytesIO(old.data)) as packed:
        manifest = json.loads(packed.read("manifest.json"))
        assert manifest["tables"]["people"][0]["given_name"] == "Anica"
        assert manifest["export"]["kind"] == "overwritten-version"
        assert manifest["export"]["created_at"]
    assert "Anica" not in client.get("/trees/1/graph").get_data(as_text=True)

    late_cancel = client.post(
        "/trees/1/restore/cancel",
        json={"token": preview["token"]},
        headers={"X-Tree-Generation": restored["generation"]},
    )
    assert late_cancel.status_code == 200 and not late_cancel.get_json()["cancelled"]
    assert client.get(restored["overwritten_backup_url"]).status_code == 200
    client.post("/trees", data={"name": "Drugo"})
    assert (
        client.get(
            restored["overwritten_backup_url"].replace("/trees/1/", "/trees/2/")
        ).status_code
        == 404
    )


def test_failed_overwritten_export_prevents_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from matricula_pipeline import archives

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    import re
    from urllib.parse import unquote

    backup = client.get("/trees/1/backup")
    filename = unquote(backup.headers["X-Backup-Filename"])
    assert re.fullmatch(
        r"kopija-rodovnika_Prvo_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}\.zip", filename
    )
    assert filename in backup.headers["Content-Disposition"]
    archive = backup.data
    client.patch(
        "/trees/1/people/1/fields",
        json={"field": "given_name", "expected": "Ana", "value": "Anica"},
    )
    preview = client.post(
        "/trees/1/restore/preview", data={"file": (io.BytesIO(archive), "backup.zip")}
    ).get_json()

    def fail_export(*_args: object, **_kwargs: object) -> bytes:
        raise OSError("test export failure")

    monkeypatch.setattr(archives, "export_archive", fail_export)
    response = client.post("/trees/1/restore", json={**preview, "confirm": True})
    assert response.status_code == 400
    assert client.get("/trees/1/people/1/fields").get_json()["given_name"] == "Anica"
    assert not list((tmp_path / "media" / ".restore").glob("*/overwritten.zip"))


def test_backup_skips_missing_binary_preserves_report_and_can_restore(
    tmp_path: Path,
) -> None:
    import json
    import time

    from PIL import Image

    from matricula_pipeline.media import MediaRepository

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    media_ids: list[str] = []
    for color in ("red", "blue"):
        image = io.BytesIO()
        Image.new("RGB", (40, 30), color).save(image, "JPEG")
        response = client.post(
            "/trees/1/media/uploads",
            data={
                "file": (io.BytesIO(image.getvalue()), "photo.jpg"),
                "person_ids": "1",
            },
        )
        job: dict[str, Any] = {}
        for _ in range(300):
            job = client.get(response.headers["Location"]).get_json()
            if job["status"] == "ready":
                break
            time.sleep(0.02)
        assert job["status"] == "ready"
        media_ids.append(job["media_id"])
    repo = MediaRepository(tmp_path / "tree.db")
    item = repo.item(1, media_ids[0])
    assert item
    repo.initialize_media()
    repo.file_path(item).unlink()
    response = client.get("/trees/1/backup")
    assert (
        response.status_code == 200
        and response.headers["X-Backup-Missing-Files"] == "1"
    )
    with zipfile.ZipFile(io.BytesIO(response.data)) as packed:
        manifest = json.loads(packed.read("manifest.json"))
        assert len(manifest["files"]) == 1
        assert manifest["tables"]["people"][0]["given_name"] == "Ana"
        assert manifest["unavailable"]["media_items"][0]["id"] == media_ids[0]
        assert manifest["unavailable"]["media_links"]
        assert "MANJKAJOCE-DATOTEKE.txt" in packed.namelist()
    preview = client.post(
        "/trees/1/restore/preview",
        data={"file": (io.BytesIO(response.data), "backup.zip")},
    )
    assert preview.status_code == 200, preview.get_json()
    restored = client.post(
        "/trees/1/restore",
        json={
            "token": preview.get_json()["token"],
            "expected": preview.get_json()["expected"],
            "confirm": True,
        },
    )
    assert restored.status_code == 200
    assert repo.item(1, media_ids[1])
    assert repo.item(1, media_ids[0]) is None


def test_restore_deleted_parent_blocks_occupied_slot_then_restores_all(
    tmp_path: Path,
) -> None:
    from matricula_pipeline.media import MediaRepository

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    for name in ("Oče", "Otrok", "Drug oče"):
        client.post(
            "/trees/1/people",
            data={
                "given_name": name,
                "sex": "male",
                "birth_date_year": "1880",
                "death_date_year": "1940",
            },
        )
    repo = MediaRepository(tmp_path / "tree.db")
    repo.add_link(1, 1, 2, "biological")
    preview = client.get("/trees/1/people/1/delete").get_json()
    change = client.post(
        "/trees/1/people/1/delete",
        json={"expected": preview["snapshot"], "confirm": True},
    ).get_json()["change"]
    repo.add_link(1, 3, 2, "biological")
    response = client.post("/trees/1/undo", json={"change": change, "confirm": True})
    assert (
        response.status_code == 409 and "ročno odstrani" in response.get_json()["error"]
    )
    assert repo.get_person(1, 1) is None
    with repo.connection() as c:
        c.execute("DELETE FROM family_links WHERE tree_id=1 AND parent_id=3")
    assert (
        client.post(
            "/trees/1/undo", json={"change": change, "confirm": True}
        ).status_code
        == 200
    )
    assert repo.get_person(1, 1)
    assert len(repo.list_events(1, 1)) == 2
    assert any(link.parent_id == 1 and link.child_id == 2 for link in repo.links(1))


def test_readonly_children_show_birth_and_death_dates(tmp_path: Path) -> None:
    from matricula_pipeline.media import MediaRepository

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees/1/people", data={"given_name": "Oče", "sex": "male"})
    client.post(
        "/trees/1/people",
        data={
            "given_name": "Otrok",
            "sex": "female",
            "birth_date_year": "1880",
            "death_date_year": "1940",
        },
    )
    MediaRepository(tmp_path / "tree.db").add_link(1, 1, 2, "biological")
    html = client.get("/trees/1/graph?focus=1&mode=view").get_data(as_text=True)
    assert "Rojstvo: 1880" in html and "Smrt: 1940" in html


@pytest.mark.parametrize("trash", [False, True])
def test_missing_binary_does_not_block_person_undo_but_blocks_file_restore(
    tmp_path: Path,
    trash: bool,
) -> None:
    import time

    from PIL import Image

    from matricula_pipeline.media import MediaRepository

    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post(
        "/trees/1/people",
        data={"given_name": "Ana", "sex": "female", "birth_date_year": "1880"},
    )
    image = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(image, "JPEG")
    response = client.post(
        "/trees/1/media/uploads",
        data={"file": (io.BytesIO(image.getvalue()), "photo.jpg"), "person_ids": "1"},
    )
    job: dict[str, Any] = {}
    for _ in range(300):
        job = client.get(response.headers["Location"]).get_json()
        if job["status"] == "ready":
            break
        time.sleep(0.02)
    assert job["status"] == "ready"
    media_id = job["media_id"]
    assert (
        client.post(
            "/trees/1/people/1/profile",
            json={
                "media_id": media_id,
                "x1": 0,
                "x2": 20,
                "y1": 0,
                "y2": 20,
                "expected": None,
            },
        ).status_code
        == 200
    )
    change = client.patch(
        "/trees/1/people/1/fields",
        json={"field": "description", "expected": "", "value": "Opis"},
    ).get_json()["change"]
    trashed = None
    if trash:
        trashed = client.post(
            f"/trees/1/media/{media_id}/trash",
            data={"confirm": "yes", "expected": "active"},
            headers={"Accept": "application/json"},
        ).get_json()["change"]
    repo = MediaRepository(tmp_path / "tree.db")
    repo.initialize_media()
    item = repo.item(1, media_id)
    assert item
    repo.file_path(item).unlink()
    assert (
        client.post(
            "/trees/1/undo", json={"change": change, "confirm": True}
        ).status_code
        == 200
    )
    person = repo.get_person(1, 1)
    assert person and person.description == ""
    if trashed:
        failed = client.post("/trees/1/undo", json={"change": trashed, "confirm": True})
        assert (
            failed.status_code == 409
            and "trajno odstranjena" in failed.get_json()["error"]
        )
        assert repo.items(1, "trash")[0]["id"] == media_id
    preview = client.get("/trees/1/people/1/delete").get_json()
    deleted = client.post(
        "/trees/1/people/1/delete",
        json={"expected": preview["snapshot"], "confirm": True},
    ).get_json()["change"]
    assert (
        client.post(
            "/trees/1/undo", json={"change": deleted, "confirm": True}
        ).status_code
        == 200
    )
    assert repo.get_person(1, 1) and len(repo.list_events(1, 1)) == 1
    assert repo.profile_selections(1)[1]["media_id"] == media_id
    restored_item = repo.items(1, "trash" if trash else "active")[0]
    assert restored_item["id"] == media_id
    with repo.connection() as c:
        assert c.execute(
            "SELECT 1 FROM media_links WHERE tree_id=1 AND media_id=? "
            "AND kind='person' AND target_id=1",
            (media_id,),
        ).fetchone()
