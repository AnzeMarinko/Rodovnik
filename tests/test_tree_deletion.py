"""Explicit tree deletion removes only the confirmed tree and its material."""

import io
import re
from pathlib import Path

from flask.testing import FlaskClient
from PIL import Image

from matricula_pipeline import create_app
from matricula_pipeline.media import MediaRepository
from matricula_pipeline.normalization import PreparedMedia


def confirmed_deletion(client: FlaskClient, tree_id: int) -> dict[str, str]:
    html = client.get(f"/trees/{tree_id}/delete").get_data(as_text=True)
    return {
        "confirmation": "izbriši",
        **dict(re.findall(r'name="(confirm_[a-z]+)" value="([0-9]+)"', html)),
    }


def test_tree_deletion_requires_exact_confirmation(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Družina <Marinko>"})
    client.post("/trees", data={"name": "Drugo drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    index = client.get("/").get_data(as_text=True)
    assert 'href="/trees/1/delete"' in index
    confirmation = client.get("/trees/1/delete")
    assert confirmation.status_code == 200
    assert "Res izbriši drevo Družina &lt;Marinko&gt;" in confirmation.get_data(
        as_text=True
    )
    for value in ("", "izbrisi", "IZBRIŠI", "izbriši "):
        assert (
            client.post("/trees/1/delete", data={"confirmation": value}).status_code
            == 400
        )
        assert client.get("/trees/1").status_code == 200
    assert (
        client.post("/trees/1/delete", data=confirmed_deletion(client, 1)).status_code
        == 303
    )
    assert client.get("/trees/1").status_code == 404
    assert client.get("/trees/1/delete").status_code == 404
    assert client.get("/trees/2").status_code == 200
    response = client.post("/trees", data={"name": "Novo drevo"})
    assert response.headers["Location"] == "/trees/3"


def test_deletion_removes_files_and_prevents_pending_publication(
    tmp_path: Path,
) -> None:
    database = tmp_path / "tree.db"
    client = create_app(database).test_client()
    for name in ("Prvo", "Drugo"):
        client.post("/trees", data={"name": name})
    repository = MediaRepository(database)
    repository.initialize_family()
    repository.initialize_media()
    payload: dict[str, object] = {"links": [], "title": "Slika"}
    image = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(image, "JPEG")
    for tree_id in (1, 2):
        path = tmp_path / f"prepared-{tree_id}.jpg"
        path.write_bytes(image.getvalue())
        repository.begin_upload(tree_id, f"ready-{tree_id}", payload)
        prepared = PreparedMedia(path, "image", "image/jpeg", 20, 20, "{}")
        assert repository.publish(f"ready-{tree_id}", prepared)
    repository.begin_upload(1, "pending", payload)
    cache = tmp_path / "media" / "cache" / "1"
    cache.mkdir(parents=True)
    (cache / "thumb.jpg").write_bytes(image.getvalue())
    assert (
        client.post("/trees/1/delete", data=confirmed_deletion(client, 1)).status_code
        == 303
    )
    assert not (tmp_path / "media" / "1").exists()
    assert not cache.exists()
    assert repository.items(2)
    assert repository.file_path(repository.items(2)[0]).exists()
    pending = tmp_path / "pending.jpg"
    pending.write_bytes(image.getvalue())
    assert (
        repository.publish(
            "pending", PreparedMedia(pending, "image", "image/jpeg", 20, 20, "{}")
        )
        is None
    )
    assert repository.job(1, "pending") is None
    assert repository.get_tree(1) is None


def test_all_groups_and_current_counts_must_be_confirmed(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    confirmation = confirmed_deletion(client, 1)
    assert (
        client.post("/trees/1/delete", data={"confirmation": "izbriši"}).status_code
        == 400
    )
    for key in ("confirm_people", "confirm_connections", "confirm_media"):
        partial = {k: v for k, v in confirmation.items() if k != key}
        assert client.post("/trees/1/delete", data=partial).status_code == 400
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    assert client.post("/trees/1/delete", data=confirmation).status_code == 400
    assert client.get("/trees/1").status_code == 200
    confirmation = confirmed_deletion(client, 1)
    assert confirmation["confirm_people"] == "1"
    assert client.post("/trees/1/delete", data=confirmation).status_code == 303


def test_rename_keeps_tree_identity_and_other_trees(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Prvo"})
    client.post("/trees", data={"name": "Drugo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    assert client.get("/trees/1/rename").status_code == 200
    assert client.post("/trees/1/rename", data={"name": "  "}).status_code == 400
    assert (
        client.post("/trees/1/rename", data={"name": " Družina <Marinko> "}).status_code
        == 303
    )
    assert "Družina &lt;Marinko&gt;" in client.get("/").get_data(as_text=True)
    repository = MediaRepository(tmp_path / "tree.db")
    first = repository.get_tree(1)
    second = repository.get_tree(2)
    assert first and first.name == "Družina <Marinko>" and first.person_count == 1
    assert second and second.name == "Drugo"
    assert client.get("/trees/999/rename").status_code == 404


def test_tree_names_are_unique_for_creation_and_rename(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Družina Marinko"})
    for name in ("Družina Marinko", "DRUŽINA MARINKO", " družina   marinko "):
        response = client.post("/trees", data={"name": name})
        assert response.status_code == 400
        assert "Drevo s tem imenom že obstaja" in response.get_data(as_text=True)
    client.post("/trees", data={"name": "Drugo"})
    response = client.post("/trees/2/rename", data={"name": "družina marinko"})
    assert response.status_code == 400
    assert 'value="družina marinko"' in response.get_data(as_text=True)
    assert (
        client.post("/trees/1/rename", data={"name": "Družina Marinko"}).status_code
        == 303
    )
    assert (
        client.post("/trees/1/rename", data={"name": "DRUŽINA MARINKO"}).status_code
        == 303
    )
    repository = MediaRepository(tmp_path / "tree.db")
    assert len(repository.list_trees()) == 2
    second = repository.get_tree(2)
    assert second and second.name == "Drugo"
