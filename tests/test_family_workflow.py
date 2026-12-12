"""Acceptance contracts for family editing, sources and conditional field saves."""

from pathlib import Path
from typing import cast

import pytest
from flask import Flask
from flask.testing import FlaskClient

from matricula_pipeline import create_app


@pytest.fixture
def app(tmp_path: Path) -> Flask:
    return create_app(tmp_path / "family.db")


def setup_people(app: Flask) -> tuple[FlaskClient, str, list[str]]:
    client = app.test_client()
    tree = client.post("/trees", data={"name": "Družina"}).headers["Location"]
    urls: list[str] = []
    for name in ("Ana", "Boris", "Cene"):
        response = client.post(
            tree + "/people",
            data={"given_name": name, "sex": "female" if name == "Ana" else "male"},
        )
        assert response.status_code == 303
        urls.append(response.headers["Location"])
    return client, tree, urls


def test_required_sex_and_inline_events_are_atomic(app: Flask) -> None:
    c = app.test_client()
    tree = c.post("/trees", data={"name": "Drevo"}).headers["Location"]
    assert c.post(tree + "/people", data={"given_name": "Ana"}).status_code == 400
    response = c.post(
        tree + "/people",
        data={
            "given_name": "Ana",
            "sex": "female",
            "occupation": "Šivilja",
            "residence": "Poljane",
            "birth_date_year": "1880",
            "birth_place": "Loka",
            "death_date_year": "1940",
            "death_place": "Ljubljana",
        },
    )
    assert response.status_code == 303
    text = c.get(response.headers["Location"]).get_data(as_text=True)
    assert all(
        value in text for value in ("1880", "1940", "Šivilja", "Poljane", "Ljubljana")
    )
    assert (
        c.post(
            tree + "/people",
            data={
                "given_name": "Napačna",
                "sex": "female",
                "birth_date_year": "1900",
                "birth_date_month": "2",
                "birth_date_day": "29",
            },
        ).status_code
        == 400
    )
    assert "Napačna" not in c.get(tree).get_data(as_text=True)


def test_relationship_cycles_and_multiple_marriages(app: Flask) -> None:
    c, t, urls = setup_people(app)
    assert (
        c.post(
            t + "/family",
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
        c.post(
            t + "/family",
            data={
                "action": "relationship",
                "parent_id": "2",
                "child_id": "1",
                "kind": "adoptive",
            },
        ).status_code
        == 400
    )
    assert (
        c.post(
            t + "/family",
            data={
                "action": "relationship",
                "parent_id": "1",
                "child_id": "1",
                "kind": "guardian",
            },
        ).status_code
        == 400
    )
    for spouse in ("2", "3"):
        assert (
            c.post(
                t + "/family",
                data={
                    "action": "marriage",
                    "first_id": "1",
                    "second_id": spouse,
                    "place": "Loka",
                    "date_year": "1900",
                },
            ).status_code
            == 303
        )
    assert "Loka" in c.get(urls[0]).get_data(as_text=True)
    assert c.get(t + "/graph").status_code == 200
    assert c.get(t + "/people?q=Ana").status_code == 200


def test_baptism_source_is_evidence_for_birth(app: Flask) -> None:
    c, t, urls = setup_people(app)
    assert (
        c.post(
            t + "/family",
            data={
                "action": "source",
                "title": "Krstna 1880",
                "kind": "baptism",
                "parish": "Poljane",
                "book": "Krstna knjiga",
                "page": "12",
                "person_ids": ["1", "2"],
            },
        ).status_code
        == 303
    )
    text = c.get(urls[0]).get_data(as_text=True)
    assert "Krstna 1880" in text
    assert "Krstna 1880" in c.get(urls[1]).get_data(as_text=True)
    assert (
        c.post(urls[0] + "/events", data={"event_type": "baptism"}).status_code == 400
    )


def test_field_conflict_is_rechecked_and_other_fields_survive(app: Flask) -> None:
    c, _t, urls = setup_people(app)
    endpoint = urls[0] + "/fields"
    assert (
        c.patch(
            endpoint, json={"field": "occupation", "expected": "", "value": "Šivilja"}
        ).status_code
        == 200
    )
    assert (
        c.patch(
            endpoint, json={"field": "residence", "expected": "", "value": "Loka"}
        ).status_code
        == 200
    )
    conflict = c.patch(
        endpoint, json={"field": "occupation", "expected": "", "value": "Kmetica"}
    )
    assert conflict.status_code == 409
    assert conflict.get_json()["current"] == "Šivilja"
    assert (
        c.patch(
            endpoint,
            json={"field": "occupation", "expected": "Šivilja", "value": "Kmetica"},
        ).status_code
        == 200
    )
    page = c.get(urls[0]).get_data(as_text=True)
    assert "Kmetica" in page and "Loka" in page
    assert (
        c.patch(
            endpoint, json={"field": "sex", "expected": "female", "value": ""}
        ).status_code
        == 400
    )


def test_divorce_is_specific_to_union_and_sources_survive_restart(app: Flask) -> None:
    c, t, urls = setup_people(app)
    for spouse, divorced in (("2", "yes"), ("3", "no")):
        response = c.post(
            t + "/family",
            data={
                "action": "marriage",
                "first_id": "1",
                "second_id": spouse,
                "divorced": divorced,
                "date_year": "1900",
                "place": "Poljane",
                "divorce_date_year": "1905",
            },
        )
        assert response.status_code == 303
    assert (
        c.post(
            urls[0] + "/events", data={"event_type": "birth", "date_year": "1880"}
        ).status_code
        == 303
    )
    source = {
        "action": "source",
        "kind": "baptism",
        "title": "Krsti 1880",
        "parish": "Loka",
        "book": "Krstna",
        "page": "12",
        "url": "https://example.test/book",
        "crop_path": "crops/page-12.jpg",
        "person_ids": ["1", "2"],
        "event_id": "1",
        "field": "birth",
    }
    assert c.post(t + "/family", data=source).status_code == 303
    assert (
        c.post(
            t + "/family",
            data={
                "action": "source",
                "source_id": "1",
                "person_ids": ["3"],
                "field": "occupation",
            },
        ).status_code
        == 303
    )
    restarted = create_app(Path(cast(str, app.config["DATABASE"]))).test_client()
    page = restarted.get(t + "/family").get_data(as_text=True)
    assert all(
        text in page
        for text in ("Krsti 1880", "crops/page-12.jpg", "Ana", "Boris", "Cene")
    )
    assert "1905" in restarted.get(t + "/graph?focus=1").get_data(as_text=True)
    assert "Krsti 1880" in restarted.get(urls[2]).get_data(as_text=True)
    from matricula_pipeline.family import FamilyRepository

    marriages = FamilyRepository(Path(cast(str, app.config["DATABASE"]))).marriages(1)
    assert marriages[0].divorced and marriages[0].divorce_date is not None
    assert not marriages[1].divorced and marriages[1].divorce_date is None


def test_source_and_event_cannot_cross_tree_boundary(app: Flask) -> None:
    c, t, urls = setup_people(app)
    assert c.post(urls[0] + "/events", data={"event_type": "birth"}).status_code == 303
    other = c.post("/trees", data={"name": "Drugo"}).headers["Location"]
    assert (
        c.post(
            other + "/people", data={"given_name": "Druga", "sex": "female"}
        ).status_code
        == 303
    )
    assert (
        c.post(
            other + "/family",
            data={
                "action": "source",
                "title": "Tuj dogodek",
                "kind": "baptism",
                "person_ids": "1",
                "event_id": "1",
            },
        ).status_code
        == 400
    )
    assert (
        c.patch(
            other + "/people/1/events/1/fields",
            json={"field": "place", "expected": "", "value": "Tuji kraj"},
        ).status_code
        == 404
    )
    assert "Tuji kraj" not in c.get(urls[0]).get_data(as_text=True)
    assert (
        c.post(
            t + "/family",
            data={"action": "source", "title": "Nepopoln", "kind": "baptism"},
        ).status_code
        == 303
    )
    assert "Nepopoln vir" in c.get(t + "/family").get_data(as_text=True)


def test_impossible_chronology_warns_without_blocking_and_care_is_distinct(
    app: Flask,
) -> None:
    c, t, urls = setup_people(app)
    for url, year in zip(urls[:2], ("1900", "1880"), strict=True):
        assert (
            c.post(
                url + "/events", data={"event_type": "birth", "date_year": year}
            ).status_code
            == 303
        )
    for parent, child, kind in (("1", "2", "biological"), ("2", "1", "guardian")):
        assert (
            c.post(
                t + "/family",
                data={
                    "action": "relationship",
                    "parent_id": parent,
                    "child_id": child,
                    "kind": kind,
                },
            ).status_code
            == 303
        )
    assert "Preveri datume" in c.get(urls[0]).get_data(as_text=True)
    graph = c.get(t + "/graph").get_data(as_text=True)
    assert "family-edge guardian" in graph
    assert graph.count('class="graph-person') == 2


def test_conditional_save_rechecks_resolution_and_validates_dates(app: Flask) -> None:
    c, t, urls = setup_people(app)
    endpoint = urls[0] + "/fields"

    def patch(expected: str, value: str) -> int:
        return c.patch(
            endpoint, json={"field": "occupation", "expected": expected, "value": value}
        ).status_code

    assert patch("", "Prva") == 200
    assert patch("", "Moja") == 409
    assert patch("Prva", "Vmesna") == 200
    assert patch("Prva", "Moja") == 409
    assert patch("Vmesna", "Usklajena") == 200
    assert (
        c.post(
            urls[0] + "/events", data={"event_type": "birth", "date_year": "1880"}
        ).status_code
        == 303
    )
    from matricula_pipeline.family import FamilyRepository, event_values

    repository = FamilyRepository(Path(cast(str, app.config["DATABASE"])))
    current = event_values(repository.list_events(1, 1)[0])["date"]
    response = c.patch(
        urls[0] + "/events/1/fields",
        json={
            "field": "date",
            "expected": current,
            "value": {
                "qualifier": "exact",
                "start": {"year": 1900, "month": 2, "day": 29},
                "end": None,
            },
        },
    )
    assert response.status_code == 400
    assert event_values(repository.list_events(1, 1)[0])["date"] == current
    assert (
        c.patch(
            endpoint,
            json={"field": "occupation", "expected": "Usklajena", "value": "Končna"},
        ).get_json()["before"]
        == "Usklajena"
    )
    assert c.get(t + "/people?q=Končna").status_code == 200


def test_form_save_rejects_stale_profile_without_partial_write(app: Flask) -> None:
    import json

    c, _t, urls = setup_people(app)
    snapshot = c.get(urls[0] + "/fields").get_json()
    assert (
        c.patch(
            urls[0] + "/fields",
            json={"field": "occupation", "expected": "", "value": "Prva"},
        ).status_code
        == 200
    )
    response = c.post(
        urls[0] + "/edit",
        data={
            "given_name": "Ana",
            "sex": "female",
            "occupation": "Druga",
            "residence": "Novo",
            "_snapshot": json.dumps(snapshot),
        },
    )
    assert response.status_code == 409
    current = c.get(urls[0] + "/fields").get_json()
    assert current["occupation"] == "Prva" and current["residence"] == ""


def test_two_simultaneous_writes_cannot_both_replace_same_value(app: Flask) -> None:
    from concurrent.futures import ThreadPoolExecutor

    _client, _tree, urls = setup_people(app)

    def write(value: str) -> int:
        return (
            app.test_client()
            .patch(
                urls[0] + "/fields",
                json={"field": "occupation", "expected": "", "value": value},
            )
            .status_code
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, ("Kmetica", "Šivilja")))
    assert sorted(results) == [200, 409]


def test_wide_graph_limits_visible_people_and_preserves_focus(app: Flask) -> None:
    import sqlite3

    c, t, _urls = setup_people(app)
    with sqlite3.connect(cast(str, app.config["DATABASE"])) as connection:
        for person_id in range(4, 1001):
            connection.execute(
                "INSERT INTO people VALUES (?,?,?,?,?)",
                (1, person_id, f"Oseba {person_id}", "", ""),
            )
        connection.executemany(
            "INSERT INTO family_links VALUES (?,?,?,?)",
            ((1, 1000, child, "biological") for child in range(1, 1000)),
        )
    page = c.get(t + "/graph?focus=1000&depth=8").get_data(as_text=True)
    assert page.count('class="graph-person') == 250
    assert "omejen del drevesa" in page
    assert "graph-focus" in page and "Oseba 1000" in page
