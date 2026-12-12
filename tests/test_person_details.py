"""Acceptance scenarios for manual names, partial dates and personal events."""

import json
import sqlite3
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from werkzeug.datastructures import MultiDict

from matricula_pipeline import create_app
from matricula_pipeline.db import Repository
from matricula_pipeline.family import event_values


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    return tmp_path / "matricula.db"


@pytest.fixture
def client(database_path: Path) -> FlaskClient:
    app = create_app(database_path)
    app.config["TESTING"] = True
    return app.test_client()


def create_person(client: FlaskClient, name: str = "Marija") -> str:
    tree = client.post("/trees", data={"name": "Družina " + name})
    response = client.post(
        tree.headers["Location"] + "/people", data={"sex": "female", "given_name": name}
    )
    assert response.status_code == 303
    return response.headers["Location"]


def identities(person_url: str) -> tuple[int, int]:
    parts = person_url.split("/")
    return int(parts[2]), int(parts[4])


def test_names_and_extra_data_survive_restart(
    client: FlaskClient, database_path: Path
) -> None:
    """Editing a profile preserves chosen display name, variants and repeated labels."""
    person_url = create_person(client)
    response = client.post(
        person_url + "/edit",
        data=MultiDict(
            [
                (
                    "_snapshot",
                    json.dumps(client.get(person_url + "/fields").get_json()),
                ),
                ("sex", "female"),
                ("given_name", "Marija"),
                ("surname", "Kovač"),
                ("description", "Družinski spomin."),
                ("preferred_name", "Marija Novak, rojena Kovač"),
                ("name_variants", "Maria Kowatsch\nMarija Kovač"),
                ("extra_label", "Grunt"),
                ("extra_value", "Pri lipi"),
                ("extra_label", "Grunt"),
                ("extra_value", "Poznejša domačija"),
            ]
        ),
    )
    assert response.status_code == 303
    restarted = create_app(database_path).test_client()
    page = restarted.get(person_url).get_data(as_text=True)
    for text in (
        "Marija Novak, rojena Kovač",
        "Maria Kowatsch",
        "Marija Kovač",
        "Družinski spomin.",
        "Pri lipi",
        "Poznejša domačija",
    ):
        assert text in page
    person = Repository(database_path).get_person(*identities(person_url))
    assert person is not None
    assert person.name_variants == ("Maria Kowatsch", "Marija Kovač")
    assert [field.label for field in person.extra_fields] == ["Grunt", "Grunt"]


def test_invalid_extra_field_does_not_partly_update_person(client: FlaskClient) -> None:
    """An incomplete extra row rejects the whole edit and retains entered values."""
    person_url = create_person(client)
    response = client.post(
        person_url + "/edit",
        data={
            "sex": "female",
            "given_name": "Spremenjeno",
            "extra_label": "Grunt",
            "extra_value": "",
        },
    )
    assert response.status_code == 400
    assert "Spremenjeno" in response.get_data(as_text=True)
    assert "Grunt" in response.get_data(as_text=True)
    assert "Spremenjeno" not in client.get(person_url).get_data(as_text=True)


def test_new_person_with_details_is_saved_as_one_record(client: FlaskClient) -> None:
    """New person confirmation includes optional variants and extra data atomically."""
    existing = create_person(client)
    tree_url = existing.rsplit("/people/", 1)[0]
    bad = client.post(
        tree_url + "/people",
        data={
            "sex": "female",
            "given_name": "Ana",
            "extra_label": "",
            "extra_value": "Nedokončano",
        },
    )
    assert bad.status_code == 400
    assert "Nedokončano" in bad.get_data(as_text=True)
    assert "Ana" not in client.get(tree_url).get_data(as_text=True)
    good = client.post(
        tree_url + "/people",
        data={
            "sex": "female",
            "given_name": "Ana",
            "name_variants": "Anna",
            "extra_label": "Poklic",
            "extra_value": "Šivilja",
        },
    )
    assert good.status_code == 303
    page = client.get(good.headers["Location"]).get_data(as_text=True)
    assert "Anna" in page and "Šivilja" in page


@pytest.mark.parametrize("event_type,label", [("birth", "Rojstvo"), ("death", "Smrt")])
def test_distinct_personal_events_preserve_their_details(
    client: FlaskClient, database_path: Path, event_type: str, label: str
) -> None:
    """Each supported event persists its kind, place, description and arbitrary data."""
    person_url = create_person(client)
    response = client.post(
        person_url + "/events",
        data={
            "event_type": event_type,
            "date_year": "1880",
            "place": "Škofja Loka",
            "description": "Podatek iz družine.",
            "extra_label": "Hišna številka",
            "extra_value": "12",
        },
    )
    assert response.status_code == 303
    page = (
        create_app(database_path).test_client().get(person_url).get_data(as_text=True)
    )
    for text in (
        label,
        "1880",
        "Škofja Loka",
        "Podatek iz družine.",
        "Hišna številka",
        "12",
    ):
        assert text in page
    events = Repository(database_path).list_events(*identities(person_url))
    assert len(events) == 1 and events[0].event_type == event_type
    assert events[0].date is not None
    assert events[0].date.start.month is None
    assert events[0].date.start.day is None


@pytest.mark.parametrize(
    "fields,display",
    [
        ({"date_year": "1880"}, "1880"),
        ({"date_year": "1880", "date_month": "5"}, "05.1880"),
        ({"date_year": "2000", "date_month": "2", "date_day": "29"}, "29.02.2000"),
        ({"date_year": "1880", "date_qualifier": "about"}, "okoli 1880"),
        ({"date_year": "1880", "date_qualifier": "before"}, "pred 1880"),
        ({"date_year": "1880", "date_qualifier": "after"}, "po 1880"),
        (
            {"date_year": "1880", "date_end_year": "1885", "date_qualifier": "range"},
            "1880–1885",
        ),
        ({}, "Datum ni znan"),
    ],
)
def test_date_precision_and_qualifiers_are_visible(
    client: FlaskClient, fields: dict[str, str], display: str
) -> None:
    """Date precision and qualifiers remain visible without fabricated parts."""
    person_url = create_person(client)
    response = client.post(
        person_url + "/events", data={"event_type": "birth", **fields}
    )
    assert response.status_code == 303
    view = client.get(person_url).get_data(as_text=True)
    if display == "Datum ni znan":
        assert display not in view
        edit = client.get(person_url + "?mode=edit").get_data(as_text=True)
        assert display in edit
    else:
        assert display in view


@pytest.mark.parametrize(
    "fields",
    [
        {"date_year": "1900", "date_month": "2", "date_day": "29"},
        {"date_year": "1880", "date_month": "13"},
        {"date_year": "1880", "date_day": "12"},
        {"date_month": "5"},
        {"date_year": "ni znano"},
        {"date_year": "0"},
        {"date_year": "10000"},
        {"date_qualifier": "about"},
        {"date_qualifier": "range", "date_year": "1880"},
        {"date_qualifier": "range", "date_year": "1885", "date_end_year": "1880"},
        {"date_year": "1880", "date_end_year": "1885"},
        {"date_qualifier": "nonsense", "date_year": "1880"},
    ],
)
def test_invalid_date_keeps_the_form_without_creating_an_event(
    client: FlaskClient, database_path: Path, fields: dict[str, str]
) -> None:
    """Invalid dates reject the whole record and preserve the entered form."""
    person_url = create_person(client)
    response = client.post(
        person_url + "/events",
        data={"event_type": "birth", "place": "Ohrani ta kraj", **fields},
    )
    assert response.status_code == 400
    assert "Ohrani ta kraj" in response.get_data(as_text=True)
    assert Repository(database_path).list_events(*identities(person_url)) == []


def test_editing_event_preserves_precision_and_rejects_partial_updates(
    client: FlaskClient, database_path: Path
) -> None:
    """An event edit saves a complete new state; a later invalid edit preserves it."""
    person_url = create_person(client)
    assert (
        client.post(
            person_url + "/events", data={"event_type": "birth", "date_year": "1880"}
        ).status_code
        == 303
    )
    edit_url = person_url + "/events/1"
    assert (
        client.post(
            edit_url,
            data={
                "event_type": "birth",
                "date_qualifier": "about",
                "_snapshot": json.dumps(
                    event_values(
                        Repository(database_path).list_events(*identities(person_url))[
                            0
                        ]
                    )
                ),
                "date_year": "1881",
                "place": "Poljane",
            },
        ).status_code
        == 303
    )
    assert (
        client.post(
            edit_url,
            data={
                "event_type": "death",
                "date_year": "1882",
                "date_month": "2",
                "date_day": "31",
                "place": "Napačen kraj",
            },
        ).status_code
        == 400
    )
    events = Repository(database_path).list_events(*identities(person_url))
    assert len(events) == 1 and events[0].event_type == "birth"
    assert events[0].place == "Poljane"
    assert events[0].date is not None and events[0].date.start.year == 1881


def test_events_are_scoped_to_both_tree_and_person(client: FlaskClient) -> None:
    """An event cannot be edited or read through a different tree or person."""
    first = create_person(client, "Marija")
    second = create_person(client, "Janez")
    assert (
        client.post(
            first + "/events", data={"event_type": "death", "place": "Zasebni kraj"}
        ).status_code
        == 303
    )
    assert "Zasebni kraj" not in client.get(second).get_data(as_text=True)
    assert client.get(second + "/events/1/edit").status_code == 404
    assert (
        client.post(second + "/events/1", data={"event_type": "birth"}).status_code
        == 404
    )
    tree_url = first.rsplit("/people/", 1)[0]
    other = client.post(
        tree_url + "/people", data={"sex": "female", "given_name": "Ana"}
    ).headers["Location"]
    assert client.get(other + "/events/1/edit").status_code == 404
    assert (
        client.post(
            tree_url + "/people/999/events", data={"event_type": "birth"}
        ).status_code
        == 404
    )


def test_profile_edit_cannot_redirect_to_another_tree(client: FlaskClient) -> None:
    """Editing a local person ID uses the route tree, not an extra form tree field."""
    first = create_person(client, "Marija")
    second = create_person(client, "Janez")
    response = client.post(
        first + "/edit",
        data={
            "_snapshot": json.dumps(client.get(first + "/fields").get_json()),
            "sex": "female",
            "given_name": "Ana",
            "tree_id": str(identities(second)[0]),
        },
    )
    assert response.status_code == 303
    assert "Ana" in client.get(first).get_data(as_text=True)
    assert "Janez" in client.get(second).get_data(as_text=True)
    assert "Ana" not in client.get(second).get_data(as_text=True)


def test_uncertain_range_end_does_not_invent_precision(
    client: FlaskClient, database_path: Path
) -> None:
    """An overlapping partial range retains its unknown end month and day."""
    person_url = create_person(client)
    response = client.post(
        person_url + "/events",
        data={
            "event_type": "birth",
            "date_qualifier": "range",
            "date_year": "1880",
            "date_month": "12",
            "date_day": "31",
            "date_end_year": "1880",
        },
    )
    assert response.status_code == 303
    stored = Repository(database_path).list_events(*identities(person_url))[0].date
    assert stored is not None and stored.end is not None
    assert stored.end.month is None and stored.end.day is None


@pytest.mark.parametrize("operation", ["create", "edit"])
def test_database_failure_rolls_back_the_whole_person_record(
    client: FlaskClient, database_path: Path, operation: str
) -> None:
    """A failure writing extended details cannot leave a partial base-person write."""
    person_url = create_person(client)
    trigger_action = "INSERT" if operation == "create" else "UPDATE"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            f"""CREATE TRIGGER fail_details BEFORE {trigger_action} ON person_details
                BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END"""
        )
    target = (
        person_url.rsplit("/people/", 1)[0] + "/people"
        if operation == "create"
        else person_url + "/edit"
    )
    with pytest.raises(sqlite3.IntegrityError):
        client.post(
            target,
            data={
                "_snapshot": json.dumps(client.get(person_url + "/fields").get_json()),
                "sex": "female",
                "given_name": "Nedokončana",
            },
        )
    tree_id, _ = identities(person_url)
    people = Repository(database_path).list_people(tree_id)
    assert len(people) == 1 and people[0].given_name == "Marija"


def test_t01_database_is_extended_without_losing_people(database_path: Path) -> None:
    """Extending a T01 database preserves its original records."""
    with sqlite3.connect(database_path) as connection:
        connection.executescript("""
            CREATE TABLE trees (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE people (
                tree_id INTEGER NOT NULL REFERENCES trees(id), id INTEGER NOT NULL,
                given_name TEXT NOT NULL, surname TEXT NOT NULL,
                description TEXT NOT NULL, PRIMARY KEY (tree_id, id)
            );
            INSERT INTO trees VALUES (1, 'Staro drevo');
            INSERT INTO people VALUES (1, 1, 'Marija', 'Kovač', 'Ohrani opis');
        """)
    client = create_app(database_path).test_client()
    page = client.get("/trees/1/people/1").get_data(as_text=True)
    assert "Marija Kovač" in page and "Ohrani opis" in page
    assert (
        client.post(
            "/trees/1/people/1/events",
            data={"event_type": "birth", "date_year": "1880"},
        ).status_code
        == 303
    )
