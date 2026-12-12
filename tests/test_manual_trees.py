"""Acceptance coverage for creating isolated trees and their first people."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from flask.testing import FlaskClient

from matricula_pipeline import create_app


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "matricula.db"


@pytest.fixture
def client(database_path: Path) -> FlaskClient:
    app = create_app(database_path)
    app.config["TESTING"] = True
    return app.test_client()


def add_tree(client: FlaskClient, name: str) -> str:
    response = client.post("/trees", data={"name": name})
    assert response.status_code == 303
    return response.headers["Location"]


def add_person(
    client: FlaskClient,
    tree_url: str,
    given_name: str,
    surname: str = "",
    description: str = "",
) -> str:
    response = client.post(
        tree_url + "/people",
        data={
            "sex": "female",
            "given_name": given_name,
            "surname": surname,
            "description": description,
        },
    )
    assert response.status_code == 303
    return response.headers["Location"]


def test_empty_collection_offers_a_slovenian_start(client: FlaskClient) -> None:
    """An empty local collection offers tree creation without requiring a login."""
    response = client.get("/")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert 'lang="sl"' in page
    assert "Moja družinska drevesa" in page
    assert "Novo drevo" in page
    assert 'action="/trees"' in page


def test_first_person_survives_application_restart(
    client: FlaskClient, database_path: Path
) -> None:
    """Creating a tree and ancestor survives a new app using the same real database."""
    tree_url = add_tree(client, "Družina Kovač")
    person_url = add_person(
        client, tree_url, "Marija", "Kovač", "Prababica iz Škofje Loke."
    )

    restarted_client = create_app(database_path).test_client()
    assert "Družina Kovač" in restarted_client.get("/").get_data(as_text=True)
    page = restarted_client.get(person_url).get_data(as_text=True)
    assert "Marija Kovač" in page
    assert "Prababica iz Škofje Loke." in page
    assert "Začetna oseba" in page
    assert database_path.is_file()


def test_same_person_id_is_scoped_to_its_tree(client: FlaskClient) -> None:
    """Equal local person IDs in two trees resolve only inside their own tree."""
    first_tree = add_tree(client, "Kovačevi")
    second_tree = add_tree(client, "Novakovi")
    first_person = add_person(client, first_tree, "Ana", "Kovač")
    second_person = add_person(client, second_tree, "Janez", "Novak")
    assert first_person.rsplit("/", 1)[1] == second_person.rsplit("/", 1)[1]

    first_page = client.get(first_person).get_data(as_text=True)
    second_page = client.get(second_person).get_data(as_text=True)
    assert "Ana Kovač" in first_page
    assert "Janez Novak" not in first_page
    assert "Janez Novak" in second_page
    assert "Ana Kovač" not in second_page


def test_foreign_person_is_not_found_in_another_tree(client: FlaskClient) -> None:
    """A person present only in another tree cannot be read through the wrong tree."""
    first_tree = add_tree(client, "Prvo")
    second_tree = add_tree(client, "Drugo")
    add_person(client, first_tree, "Ana")
    add_person(client, second_tree, "Janez")
    foreign_person = add_person(client, second_tree, "Marija")
    foreign_id = foreign_person.rsplit("/", 1)[1]
    response = client.get(first_tree + "/people/" + foreign_id)
    assert response.status_code == 404
    assert "Marija" not in response.get_data(as_text=True)


def test_creation_uses_the_tree_in_the_url(client: FlaskClient) -> None:
    """An extra form tree ID cannot redirect a write into a different tree."""
    first_tree = add_tree(client, "Prvo")
    second_tree = add_tree(client, "Drugo")
    response = client.post(
        first_tree + "/people",
        data={
            "sex": "female",
            "given_name": "Ana",
            "surname": "Kovač",
            "tree_id": second_tree.rsplit("/", 1)[1],
        },
    )
    assert response.status_code == 303
    assert response.headers["Location"].startswith(first_tree + "/people/")
    assert "Ana Kovač" in client.get(first_tree).get_data(as_text=True)
    assert "Ana Kovač" not in client.get(second_tree).get_data(as_text=True)


def test_missing_tree_cannot_receive_a_person(client: FlaskClient) -> None:
    """A missing tree rejects creation rather than leaving an orphan person."""
    assert client.get("/trees/999").status_code == 404
    assert (
        client.post(
            "/trees/999/people", data={"sex": "female", "given_name": "Ana"}
        ).status_code
        == 404
    )
    assert "Ana" not in client.get("/").get_data(as_text=True)


def test_blank_tree_name_is_not_saved(client: FlaskClient) -> None:
    """An empty tree name keeps the form visible and creates no unnamed tree."""
    response = client.post("/trees", data={"name": "  "})
    assert response.status_code == 400
    assert "Vnesi ime drevesa." in response.get_data(as_text=True)
    assert "Tvoje prvo drevo" in client.get("/").get_data(as_text=True)


def test_missing_person_name_preserves_the_form(client: FlaskClient) -> None:
    """An empty person name is rejected without discarding the entered description."""
    tree_url = add_tree(client, "Prvo")
    response = client.post(
        tree_url + "/people",
        data={
            "sex": "female",
            "given_name": " ",
            "surname": "",
            "description": "Družinski spomin",
        },
    )
    assert response.status_code == 400
    page = response.get_data(as_text=True)
    assert "Vnesi vsaj ime ali priimek." in page
    assert "Družinski spomin" in page
    assert "Drevo še nima oseb." in client.get(tree_url).get_data(as_text=True)


def test_a_known_surname_is_enough_to_add_a_person(client: FlaskClient) -> None:
    """A partially known ancestor can be entered without inventing a given name."""
    tree_url = add_tree(client, "Prvo")
    person_url = add_person(client, tree_url, "", "Kovač")
    page = client.get(person_url).get_data(as_text=True)
    assert "Kovač" in page
    assert "Neznano ime" not in page


def test_entered_text_is_displayed_as_text(client: FlaskClient) -> None:
    """Names with SQL punctuation persist, while HTML in notes remains plain text."""
    tree_url = add_tree(client, "Družina O'Neill")
    person_url = add_person(
        client, tree_url, "Ana", "O'Neill", "<script>alert('opomba')</script>"
    )
    page = client.get(person_url).get_data(as_text=True)
    assert "O&#39;Neill" in page
    assert "&lt;script&gt;" in page
    assert "<script>" not in page


def test_data_directory_can_be_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A configured local directory owns the database rather than a fixed host path."""
    data_directory = tmp_path / "local-data"
    monkeypatch.setenv("RODOVNIK_DATA_DIR", str(data_directory))
    client = create_app().test_client()
    add_tree(client, "Lokalno drevo")
    assert (data_directory / "matricula.db").is_file()


def test_concurrent_person_creation_keeps_distinct_records(
    client: FlaskClient, database_path: Path
) -> None:
    """Two devices adding people to one tree keep all names and distinct identities."""
    tree_url = add_tree(client, "Skupno drevo")

    def create(name: str) -> str:
        return add_person(create_app(database_path).test_client(), tree_url, name)

    names = ["Ana", "Marija", "Janez", "Franc"]
    with ThreadPoolExecutor(max_workers=4) as executor:
        locations = list(executor.map(create, names))

    assert len(set(locations)) == len(names)
    for location, name in zip(locations, names, strict=True):
        assert name in client.get(location).get_data(as_text=True)


def test_web_command_exposes_local_network_and_storage_options() -> None:
    """The installed module exposes the documented host, port and data options."""
    result = subprocess.run(
        [sys.executable, "-m", "matricula_pipeline", "web", "--help"],
        check=True,
        capture_output=True,
        text=True,
    )
    for option in ("--host", "--port", "--data-dir"):
        assert option in result.stdout
