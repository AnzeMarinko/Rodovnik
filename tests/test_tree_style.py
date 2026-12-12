"""Tree appearance persistence, old database migration and scoped updates."""

import io
import json
import sqlite3
import zipfile
from pathlib import Path

from matricula_pipeline import create_app
from matricula_pipeline.media import MediaRepository


def test_tree_emblems_can_be_created_edited_and_exported(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    page = client.get("/").get_data(as_text=True)
    assert page.count('name="icon"') == 24
    assert page.count('name="color"') == 8
    response = client.post(
        "/trees", data={"name": "Prvo", "icon": "horse", "color": "blue"}
    )
    assert response.status_code == 303
    client.post("/trees", data={"name": "Drugo"})
    assert (
        client.post(
            "/trees/1/rename",
            data={"name": "Novo ime", "icon": "flower", "color": "purple"},
        ).status_code
        == 303
    )
    repo = MediaRepository(tmp_path / "tree.db")
    first, second = repo.get_tree(1), repo.get_tree(2)
    assert first and (first.name, first.icon, first.color) == (
        "Novo ime",
        "flower",
        "purple",
    )
    assert second and (second.icon, second.color) == ("tree", "green")
    page = client.get("/").get_data(as_text=True)
    assert "Roža · Vijolična" in page
    assert "tree-color-purple" in client.get("/trees/1").get_data(as_text=True)
    with zipfile.ZipFile(io.BytesIO(client.get("/trees/1/backup").data)) as archive:
        assert json.loads(archive.read("manifest.json"))["tree_style"] == {
            "icon": "flower",
            "color": "purple",
        }
    # Rename-only callers retain the chosen appearance.
    client.post("/trees/1/rename", data={"name": "Tretje ime"})
    assert repo.get_tree(1) == type(first)(1, "Tretje ime", 0, "flower", "purple")


def test_invalid_style_is_rejected_without_partial_name_change(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    assert (
        client.post(
            "/trees", data={"name": "Prvo", "icon": "<svg>", "color": "green"}
        ).status_code
        == 400
    )
    repo = MediaRepository(tmp_path / "tree.db")
    assert not repo.list_trees()
    client.post("/trees", data={"name": "Prvo"})
    assert (
        client.post(
            "/trees/1/rename",
            data={"name": "Drugo", "icon": "tree", "color": "arbitrary"},
        ).status_code
        == 400
    )
    tree = repo.get_tree(1)
    assert tree and tree.name == "Prvo" and tree.color == "green"


def test_existing_tree_receives_default_style_without_losing_identity(
    tmp_path: Path,
) -> None:
    path = tmp_path / "tree.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE trees(id INTEGER PRIMARY KEY,name TEXT NOT NULL)")
        c.execute("INSERT INTO trees VALUES(7,'Obstoječe')")
    client = create_app(path).test_client()
    tree = MediaRepository(path).get_tree(7)
    assert tree and (tree.name, tree.icon, tree.color) == ("Obstoječe", "tree", "green")
    assert client.get("/trees/7").status_code == 200
