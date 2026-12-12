"""View mode exposes data/media while edit mode retains contextual forms."""

from pathlib import Path

from matricula_pipeline import create_app


def test_tree_view_and_edit_modes_with_marriage_selection(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    for name in ("Ana", "Boris"):
        client.post(
            "/trees/1/people",
            data={
                "given_name": name,
                "sex": "female",
                "occupation": "Učitelj",
                "description": "Družinska zgodba",
                "birth_date_year": "1880",
            },
        )
    client.post(
        "/trees/1/family",
        data={
            "action": "marriage",
            "first_id": "2",
            "second_id": "1",
            "date_year": "1900",
            "place": "Poljane",
            "description": "Poročna zgodba",
        },
    )
    view = client.get("/trees/1/graph?focus=1").get_data(as_text=True)
    sidebar = view.split('<aside class="workspace-sidebar panel"')[1].split("</aside>")[
        0
    ]
    assert "<form" not in sidebar and "Dodaj otroka" not in sidebar
    assert "Učitelj" in sidebar and "1880" in sidebar and "Družinska zgodba" in sidebar
    assert "Način ogleda" in view and "Način urejanja" in view
    edit = client.get("/trees/1/graph?focus=1&mode=edit").get_data(as_text=True)
    assert "data-autosave=" in edit and "Dodaj otroka" in edit
    assert "mode=edit" in edit
    marriage = client.get("/trees/1/graph?marriage=1").get_data(as_text=True)
    sidebar = marriage.split('<aside class="workspace-sidebar panel"')[1].split(
        "</aside>"
    )[0]
    assert (
        "<form" not in sidebar and "Poročna zgodba" in sidebar and "Poljane" in sidebar
    )
    assert "Boris" in sidebar and "Ana" in sidebar
    assert client.get("/trees/1/graph?marriage=999").status_code == 404
    client.post("/trees", data={"name": "Drugo"})
    assert client.get("/trees/2/graph?marriage=1").status_code == 404


def test_sparse_view_omits_missing_person_and_marriage_data(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    for name in ("Ana", "Boris"):
        client.post("/trees/1/people", data={"given_name": name, "sex": "female"})
    view = client.get("/trees/1/graph?focus=1").get_data(as_text=True)
    sidebar = view.split('<aside class="workspace-sidebar panel"')[1].split("</aside>")[
        0
    ]
    assert "Ana" in sidebar
    for missing in (
        "Ni podatka",
        "Datum ni znan",
        "Dogodki še niso",
        "Rojstvo in smrt",
        "<h3>Viri</h3>",
        "? – ?",
    ):
        assert missing not in sidebar
    assert 'data-hover-person="1"' in view
    client.post(
        "/trees/1/people/1/events/inline",
        data={"event_type": "birth", "place": "Poljane"},
    )
    view = client.get("/trees/1/graph?focus=1").get_data(as_text=True)
    sidebar = view.split('<aside class="workspace-sidebar panel"')[1].split("</aside>")[
        0
    ]
    assert "Poljane" in sidebar and "Datum ni znan" not in sidebar
    client.post(
        "/trees/1/family",
        data={"action": "marriage", "first_id": "1", "second_id": "2"},
    )
    view = client.get("/trees/1/graph?focus=1&marriage=1").get_data(as_text=True)
    sidebar = view.split('<aside class="workspace-sidebar panel"')[1].split("</aside>")[
        0
    ]
    assert "Ana" in sidebar and "Boris" in sidebar
    assert "Ni vnesen" not in sidebar and "Datum ni znan" not in sidebar
