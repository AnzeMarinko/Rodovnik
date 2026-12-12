"""Acceptance coverage for contextual tree editing."""

from pathlib import Path

from matricula_pipeline import create_app


def test_related_child_and_second_parent_are_saved_together(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    for name, sex in (("Ana", "female"), ("Boris", "male")):
        client.post("/trees/1/people", data={"given_name": name, "sex": sex})
    result = client.post(
        "/trees/1/people/1/relatives",
        data={
            "relation": "child",
            "given_name": "Cene",
            "sex": "male",
            "other_parent": "2",
            "birth_date_year": "1910",
        },
    )
    assert result.status_code == 303
    graph = client.get(result.headers["Location"]).get_data(as_text=True)
    assert "Cene" in graph and "1910" in graph
    table = client.get("/trees/1/people").get_data(as_text=True)
    assert "Ana" in table and "Boris" in table and "Starši" in table


def test_invalid_relative_does_not_leave_partial_person(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    result = client.post(
        "/trees/1/people/1/relatives",
        data={
            "relation": "child",
            "given_name": "Ne shrani",
            "sex": "male",
            "other_parent": "999",
        },
    )
    assert result.status_code == 400
    assert "Ne shrani" not in client.get("/trees/1/people").get_data(as_text=True)


def test_sources_tab_contains_only_sources_and_context_is_prefilled(
    tmp_path: Path,
) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    source_page = client.get("/trees/1/family").get_data(as_text=True)
    assert "Starši in skrbniki" not in source_page
    assert "Dodaj zakon" not in source_page
    graph = client.get("/trees/1/graph?focus=1&panel=source").get_data(as_text=True)
    assert 'name="focus" value="1"' in graph
    assert 'value="1" selected' in graph
    assert "data-tree-viewport" in graph and 'name="depth"' in graph


def test_spouse_creation_includes_marriage(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    response = client.post(
        "/trees/1/people/1/relatives",
        data={
            "relation": "spouse",
            "given_name": "Boris",
            "sex": "male",
            "date_year": "1900",
            "place": "Loka",
        },
    )
    assert response.status_code == 303
    page = client.get("/trees/1/graph?focus=1").get_data(as_text=True)
    assert "1900" in page and "Loka" in page and "Boris" in page


def test_existing_relatives_still_reject_ancestry_cycles(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    for name in ("Ana", "Boris"):
        client.post("/trees/1/people", data={"given_name": name, "sex": "female"})
    assert (
        client.post(
            "/trees/1/people/1/relatives",
            data={
                "relation": "child",
                "existing_id": "2",
            },
        ).status_code
        == 303
    )
    assert (
        client.post(
            "/trees/1/people/2/relatives",
            data={
                "relation": "child",
                "existing_id": "1",
            },
        ).status_code
        == 400
    )


def test_inline_event_and_contextual_source_return_to_tree(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    client.post("/trees/1/people", data={"given_name": "Ana", "sex": "female"})
    response = client.post(
        "/trees/1/people/1/events/inline",
        data={
            "event_type": "birth",
            "date_year": "1880",
            "place": "Loka",
        },
    )
    assert (
        response.status_code == 303 and "graph?focus=1" in response.headers["Location"]
    )
    result = client.post(
        "/trees/1/family",
        data={
            "action": "source",
            "focus": "1",
            "person_ids": "1",
            "kind": "baptism",
            "title": "Krsti 1880",
        },
    )
    assert result.status_code == 303 and "graph?focus=1" in result.headers["Location"]
    assert "data-tree-viewport" in client.get("/trees/1/people/1").get_data(
        as_text=True
    )


def test_failed_second_link_rolls_back_new_child_and_first_link(tmp_path: Path) -> None:
    import sqlite3

    import pytest

    database = tmp_path / "tree.db"
    app = create_app(database)
    app.config["TESTING"] = True
    client = app.test_client()
    client.post("/trees", data={"name": "Drevo"})
    for name in ("Ana", "Boris"):
        client.post("/trees/1/people", data={"given_name": name, "sex": "female"})
    with sqlite3.connect(database) as connection:
        connection.executescript("""
            CREATE TRIGGER fail_second_parent BEFORE INSERT ON family_links
            WHEN NEW.parent_id=2
            BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END;
        """)
    with pytest.raises(sqlite3.IntegrityError):
        client.post(
            "/trees/1/people/1/relatives",
            data={
                "relation": "child",
                "given_name": "Cene",
                "sex": "male",
                "other_parent": "2",
                "birth_date_year": "1910",
            },
        )
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 2
        assert (
            connection.execute("SELECT COUNT(*) FROM family_links").fetchone()[0] == 0
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM person_events").fetchone()[0] == 0
        )
