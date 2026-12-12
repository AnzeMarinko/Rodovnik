"""Actual encoded inputs exercise normalization, cancellation and profile lifecycle."""

import io
import subprocess
from pathlib import Path

import pillow_heif
import pytest
from PIL import Image
from pypdf import PdfWriter
from test_media_workflow import picture, wait_job

from matricula_pipeline import create_app
from matricula_pipeline.media import MediaRepository
from matricula_pipeline.normalization import MediaError, normalize


def test_heic_alpha_orientation_and_pdf(tmp_path: Path) -> None:
    image = Image.new("RGB", (120, 80), "#cc8866")
    heif = pillow_heif.from_pillow(image)
    source = tmp_path / "photo.heic"
    heif.save(source, quality=95)  # pyright: ignore[reportUnknownMemberType]
    result = normalize(source, tmp_path, 60)
    assert result.mime == "image/jpeg" and (result.width, result.height) == (120, 80)
    with Image.open(result.path) as converted:
        actual = converted.convert("RGB").getpixel((20, 20))
        expected = image.getpixel((20, 20))
        assert isinstance(actual, tuple) and isinstance(expected, tuple)
        assert max(abs(a - b) for a, b in zip(actual, expected, strict=True)) < 10
    multi = tmp_path / "multi.heic"
    heif.save(multi, append_images=[pillow_heif.from_pillow(image)[0]])  # pyright: ignore[reportUnknownMemberType]
    with pytest.raises(MediaError, match="Večslikovni"):
        normalize(multi, tmp_path, 60)
    hdr = tmp_path / "hdr.heic"
    high_depth = Image.frombytes("I;16", (64, 64), b"\x00\x80" * 4096)
    pillow_heif.from_pillow(high_depth).save(hdr)  # pyright: ignore[reportUnknownMemberType]
    with pytest.raises(MediaError, match="HDR"):
        normalize(hdr, tmp_path, 60)
    alpha = tmp_path / "alpha.heic"
    pillow_heif.from_pillow(Image.new("RGBA", (80, 60), (50, 100, 150, 80))).save(alpha)  # pyright: ignore[reportUnknownMemberType]
    assert normalize(alpha, tmp_path, 60).mime == "image/png"
    rotated = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[274] = 6
    image.save(rotated, exif=exif)
    prepared = normalize(rotated, tmp_path, 60)
    assert (prepared.width, prepared.height) == (80, 120)
    pdf = tmp_path / "record.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(pdf)
    assert normalize(pdf, tmp_path, 60).mime == "application/pdf"


@pytest.mark.parametrize(
    "extension,arguments,expected",
    [
        (
            "mov",
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=red:s=64x64:r=10",
                "-t",
                "0.3",
                "-c:v",
                "mpeg4",
            ],
            "video/mp4",
        ),
        (
            "mp4",
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=64x64:r=10",
                "-t",
                "0.3",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
            ],
            "video/mp4",
        ),
        (
            "mov",
            [
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440",
                "-t",
                "0.3",
                "-c:a",
                "pcm_s16le",
            ],
            "audio/mpeg",
        ),
        (
            "mp3",
            [
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440",
                "-t",
                "0.3",
                "-c:a",
                "libmp3lame",
            ],
            "audio/mpeg",
        ),
    ],
)
def test_actual_av_inputs(
    tmp_path: Path, extension: str, arguments: list[str], expected: str
) -> None:
    source = tmp_path / ("input." + extension)
    subprocess.run(["ffmpeg", "-v", "error", *arguments, str(source)], check=True)
    result = normalize(source, tmp_path, 60)
    assert result.mime == expected
    if extension in {"mp3", "mp4"}:
        assert result.path.read_bytes() == source.read_bytes()


def test_failed_replacement_and_stale_generation_preserve_material(
    tmp_path: Path,
) -> None:
    database = tmp_path / "tree.db"
    client = create_app(database).test_client()
    client.post("/trees", data={"name": "Drevo"})
    response = client.post(
        "/trees/1/media/uploads", data={"file": (io.BytesIO(picture()), "photo.jpg")}
    )
    media_id = wait_job(client, response.headers["Location"])["media_id"]
    original = client.get(f"/trees/1/media/{media_id}/file").data
    failed = client.post(
        "/trees/1/media/uploads",
        data={
            "replace_id": media_id,
            "expected_version": "1",
            "file": (io.BytesIO(b"not an image"), "fake.jpg"),
        },
    )
    assert wait_job(client, failed.headers["Location"])["status"] == "error"
    assert client.get(f"/trees/1/media/{media_id}/file").data == original
    assert not list((tmp_path / "media" / ".work").glob("*/input"))
    repo = MediaRepository(database)
    repo.initialize_family()
    repo.initialize_media()
    # The real publish boundary checks the same generation used when admitting work.
    repo.begin_upload(1, "stale", {"links": [], "title": "Staro", "replace_id": ""})
    import sqlite3

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE media_generation SET generation='new' WHERE tree_id=1"
        )
    file = tmp_path / "new.jpg"
    file.write_bytes(picture())
    prepared = normalize(file, tmp_path, 60)
    with pytest.raises(MediaError, match="obnovljeno"):
        repo.publish("stale", prepared)
    assert len(repo.items(1)) == 1


def test_profile_restore_never_overwrites_newer_selection(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    identifiers: list[str] = []
    for _ in range(2):
        response = client.post(
            "/trees/1/media/uploads",
            data={"person_ids": "1", "file": (io.BytesIO(picture()), "face.jpg")},
        )
        identifiers.append(
            str(wait_job(client, response.headers["Location"])["media_id"])
        )
    first = {"media_id": identifiers[0], "x1": 0, "x2": 100, "y1": 0, "y2": 100}
    assert (
        client.post(
            "/trees/1/people/1/profile", json={**first, "expected": None}
        ).status_code
        == 200
    )
    client.post(
        f"/trees/1/media/{identifiers[0]}/trash",
        data={"confirm": "yes", "expected": "active"},
    )
    assert client.get("/trees/1/people/1/profile/image").status_code == 404
    second = {**first, "media_id": identifiers[1]}
    assert (
        client.post(
            "/trees/1/people/1/profile", json={**second, "expected": first}
        ).status_code
        == 200
    )
    client.post(f"/trees/1/media/{identifiers[0]}/restore", json={"expected": "trash"})
    repo = MediaRepository(tmp_path / "tree.db")
    repo.initialize_media()
    assert repo.profiles(1)[1]["media_id"] == identifiers[1]


def test_cancelled_work_and_abandoned_workspace_are_not_published(
    tmp_path: Path,
) -> None:
    from matricula_pipeline.normalization import CANCEL_CHECK, run_media

    token = CANCEL_CHECK.set(lambda: True)
    try:
        with pytest.raises(MediaError, match="preklicana"):
            run_media(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440",
                    "-t",
                    "60",
                    "-f",
                    "null",
                    "-",
                ]
            )
    finally:
        CANCEL_CHECK.reset(token)
    database = tmp_path / "tree.db"
    client = create_app(database).test_client()
    client.post("/trees", data={"name": "Drevo"})
    repo = MediaRepository(database)
    repo.initialize_media()
    repo.begin_upload(
        1, "abandoned", {"links": [], "title": "Prekinjeno", "replace_id": ""}
    )
    work = tmp_path / "media" / ".work" / "abandoned"
    work.mkdir()
    (work / "input").write_bytes(picture())
    create_app(database)
    assert not work.exists()
    job = repo.job(1, "abandoned")
    assert job is not None and job["status"] == "error"
    repo.begin_upload(
        1, "cancelled", {"links": [], "title": "Preklicano", "replace_id": ""}
    )
    repo.job_status("cancelled", "cancelled")
    source = tmp_path / "source.jpg"
    source.write_bytes(picture())
    assert repo.publish("cancelled", normalize(source, tmp_path, 60)) is None
    assert repo.items(1) == []


def test_invalid_crops_and_stale_metadata_are_rejected(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    response = client.post(
        "/trees/1/media/uploads",
        data={
            "person_ids": "1",
            "file": (io.BytesIO(picture()), "face.jpg"),
        },
    )
    media_id = wait_job(client, response.headers["Location"])["media_id"]
    endpoint = "/trees/1/people/1/profile"
    for coordinates in ((0, 100, 0, 50), (-1, 99, 0, 100), (0, 400, 0, 400)):
        x1, x2, y1, y2 = coordinates
        assert (
            client.post(
                endpoint,
                json={
                    "media_id": media_id,
                    "expected": None,
                    "x1": x1,
                    "x2": x2,
                    "y1": y1,
                    "y2": y2,
                },
            ).status_code
            == 400
        )
    saved = client.post(
        endpoint,
        json={
            "media_id": media_id,
            "expected": None,
            "x1": 0,
            "x2": 100,
            "y1": 0,
            "y2": 100,
        },
    )
    assert saved.status_code == 200
    assert (
        client.post(
            endpoint,
            json={
                "media_id": media_id,
                "expected": None,
                "x1": 20,
                "x2": 120,
                "y1": 20,
                "y2": 120,
            },
        ).status_code
        == 409
    )
    edit = f"/trees/1/media/{media_id}/edit"
    assert (
        client.post(
            edit,
            data={"expected_version": "1", "title": "Spremenjeno", "person_ids": "1"},
        ).status_code
        == 303
    )
    assert (
        client.post(edit, data={"expected_version": "1", "title": "Staro"}).status_code
        == 409
    )


def test_active_workspace_is_preserved_and_committed_purge_resumes(
    tmp_path: Path,
) -> None:
    import fcntl
    import sqlite3

    database = tmp_path / "tree.db"
    client = create_app(database).test_client()
    client.post("/trees", data={"name": "Drevo"})
    repo = MediaRepository(database)
    repo.initialize_media()
    repo.begin_upload(1, "locked", {"links": [], "title": "Aktivno", "replace_id": ""})
    work = tmp_path / "media" / ".work" / "locked"
    work.mkdir()
    (work / "input").write_bytes(picture())
    with (work / ".lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        create_app(database)
        assert (work / "input").exists()
    create_app(database)
    assert not work.exists()
    response = client.post(
        "/trees/1/media/uploads", data={"file": (io.BytesIO(picture()), "photo.jpg")}
    )
    media_id = wait_job(client, response.headers["Location"])["media_id"]
    item = repo.item(1, str(media_id))
    assert item is not None
    path = repo.file_path(item)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE media_items SET state='purging' WHERE id=?", (str(media_id),)
        )
    create_app(database)
    assert not path.exists() and repo.item(1, str(media_id)) is None


def test_unsupported_streams_and_duration_are_visible_errors(tmp_path: Path) -> None:
    source = tmp_path / "multiple.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=880",
            "-map",
            "0:a",
            "-map",
            "1:a",
            "-t",
            "0.3",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
    )
    with pytest.raises(MediaError, match="tokov"):
        normalize(source, tmp_path, 60)
    with pytest.raises(MediaError, match="trajanja"):
        normalize(source, tmp_path, 0.1)


def test_upload_size_limit_removes_temporary_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RODOVNIK_MAX_UPLOAD_BYTES", "16")
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    response = client.post(
        "/trees/1/media/uploads", data={"file": (io.BytesIO(picture()), "large.jpg")}
    )
    assert response.status_code == 400
    assert not list((tmp_path / "media" / ".work").iterdir())
