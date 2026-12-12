"""T07–T10 acceptance: real files, tree isolation, crop and recoverable trash."""

import io
import time
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from PIL import Image

from matricula_pipeline import create_app


def picture() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 200), "#cc8866").save(buffer, "JPEG")
    return buffer.getvalue()


def wait_job(client: FlaskClient, location: str) -> dict[str, object]:
    for _ in range(300):
        data = client.get(location).get_json()
        if data["status"] not in {"queued", "processing"}:
            return data
        time.sleep(0.02)
    raise AssertionError("Local media processing did not finish")


def test_upload_source_view_profile_crop_and_restart(tmp_path: Path) -> None:
    database = tmp_path / "tree.db"
    client = create_app(database).test_client()
    client.post("/trees", data={"name": "Drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    client.post(
        "/trees/1/family",
        data={"action": "source", "kind": "other", "title": "Album", "person_ids": "1"},
    )
    upload = client.post(
        "/trees/1/media/uploads",
        data={
            "file": (io.BytesIO(picture()), "photo.jpg"),
            "person_ids": "1",
            "source_id": "1",
        },
    )
    assert upload.status_code == 202
    job = wait_job(client, upload.headers["Location"])
    assert job["status"] == "ready", job
    media_id = job["media_id"]
    assert client.get(f"/trees/1/media/{media_id}/file").mimetype == "image/jpeg"
    result = client.post(
        "/trees/1/people/1/profile",
        json={
            "media_id": media_id,
            "x1": 10,
            "x2": 110,
            "y1": 20,
            "y2": 120,
            "expected": None,
        },
    )
    assert result.status_code == 200
    thumb = client.get("/trees/1/people/1/profile/image?size=thumb")
    assert Image.open(io.BytesIO(thumb.data)).size == (160, 160)
    full = client.get("/trees/1/people/1/profile/image?size=full")
    assert Image.open(io.BytesIO(full.data)).size == (100, 100)
    restarted = create_app(database).test_client()
    graph = restarted.get("/trees/1/graph?focus=1").get_data(as_text=True)
    assert "data-profile-thumb" in graph
    source = restarted.get("/trees/1/family").get_data(as_text=True)
    assert f"/media/{media_id}/file" in source
    client.post("/trees", data={"name": "Drugo"})
    assert client.get(f"/trees/2/media/{media_id}/file").status_code == 404
    assert not list((tmp_path / "media" / ".work").glob("*/input*"))


def test_trash_restore_unlink_and_empty_affect_one_tree(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    for name in ("Prvo", "Drugo"):
        client.post("/trees", data={"name": name})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    upload = client.post(
        "/trees/1/media/uploads",
        data={"file": (io.BytesIO(picture()), "family.jpg"), "person_ids": "1"},
    )
    media_id = wait_job(client, upload.headers["Location"])["media_id"]
    assert (
        client.post(
            f"/trees/1/media/{media_id}/unlink", json={"kind": "person", "target_id": 1}
        ).status_code
        == 200
    )
    assert client.get(f"/trees/1/media/{media_id}/file").status_code == 200
    assert "family.jpg" in client.get("/trees/1/media?unlinked=1").get_data(
        as_text=True
    )
    preview = client.get(f"/trees/1/media/{media_id}/trash").get_data(as_text=True)
    assert "Premakni v koš" in preview
    assert (
        client.post(
            f"/trees/1/media/{media_id}/trash",
            data={"confirm": "yes", "expected": "active"},
        ).status_code
        == 303
    )
    assert client.get(f"/trees/1/media/{media_id}/file").status_code == 404
    assert (
        client.post(
            f"/trees/1/media/{media_id}/restore", json={"expected": "trash"}
        ).status_code
        == 200
    )
    assert client.get(f"/trees/1/media/{media_id}/file").status_code == 200
    client.post(
        f"/trees/1/media/{media_id}/trash",
        data={"confirm": "yes", "expected": "active"},
    )
    assert (
        client.post("/trees/2/media/trash/empty", data={"confirm": "yes"}).status_code
        == 303
    )
    assert "family.jpg" in client.get("/trees/1/media?trash=1").get_data(as_text=True)
    assert (
        client.post("/trees/1/media/trash/empty", data={"confirm": "yes"}).status_code
        == 303
    )
    assert "family.jpg" not in client.get("/trees/1/media?trash=1").get_data(
        as_text=True
    )


def test_upload_preview_is_available_without_reopening_page(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees", data={"name": "Drugo"})
    response = client.post(
        "/trees/1/media/uploads",
        data={
            "file": (io.BytesIO(picture()), "new-photo.jpg"),
        },
    )
    media_id = wait_job(client, response.headers["Location"])["media_id"]
    fragment = client.get(f"/trees/1/media/{media_id}/preview")
    assert fragment.status_code == 200 and "<img " in fragment.get_data(as_text=True)
    assert client.get(f"/trees/2/media/{media_id}/preview").status_code == 404


def test_relative_data_directory_serves_uploaded_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    client = create_app(Path("data/matricula.db")).test_client()
    client.post("/trees", data={"name": "Relativna mapa"})
    uploaded = client.post(
        "/trees/1/media/uploads",
        data={
            "file": (io.BytesIO(picture()), "photo.jpg"),
            "title": "Fotografija",
        },
    )
    job = wait_job(client, uploaded.headers["Location"])
    assert job["status"] == "ready", job
    response = client.get(f"/trees/1/media/{job['media_id']}/file")
    assert response.status_code == 200
    assert response.mimetype == "image/jpeg"
    assert response.data == picture()


def test_complete_person_photo_does_not_require_register_source(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    upload = client.post(
        "/trees/1/media/uploads",
        data={
            "file": (io.BytesIO(picture()), "photo.jpg"),
            "person_ids": "1",
            "title": "Portret",
            "description": "Družinska fotografija",
            "date_text": "2026",
        },
    )
    assert wait_job(client, upload.headers["Location"])["status"] == "ready"
    library = client.get("/trees/1/media").get_data(as_text=True)
    assert "Nepopolni podatki:" not in library
    assert "Portret" not in client.get("/trees/1/media?incomplete=1").get_data(
        as_text=True
    )
    graph = client.get("/trees/1/graph?focus=1&mode=edit").get_data(as_text=True)
    assert 'name="use_as_profile" value="1"' in graph

    upload = client.post(
        "/trees/1/media/uploads",
        data={
            "file": (io.BytesIO(picture()), "partial.jpg"),
            "person_ids": "1",
            "title": "Nepopolna fotografija",
            "date_text": "2026",
        },
    )
    assert wait_job(client, upload.headers["Location"])["status"] == "ready"
    library = client.get("/trees/1/media?incomplete=1").get_data(as_text=True)
    assert "Nepopolni podatki: dopolni opis." in library
    assert "Portret" not in library
