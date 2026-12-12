"""User-facing defaults preserve explicit choices and partial date precision."""

from pathlib import Path

from matricula_pipeline import create_app


def test_spouse_at_birth_and_surnames(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    for name, sex, surname in (
        ("Ana", "female", "Kovač"),
        ("Boris", "male", "Novak"),
        ("Cene", "male", "Zupan"),
    ):
        client.post(
            "/trees/1/people", data={"given_name": name, "sex": sex, "surname": surname}
        )
    for spouse, year in (("2", "1880"), ("3", "1900")):
        client.post(
            "/trees/1/family",
            data={
                "action": "marriage",
                "first_id": "1",
                "second_id": spouse,
                "date_year": year,
            },
        )
    client.post(
        "/trees/1/people/2/events", data={"event_type": "death", "date_year": "1890"}
    )
    endpoint = "/trees/1/people/1/relative-defaults"
    early = client.get(
        endpoint, query_string={"relation": "child", "birth_date_year": "1885"}
    ).get_json()
    assert early["other_parent"] == 2 and early["surname"] == "Novak"
    later = client.get(
        endpoint, query_string={"relation": "child", "birth_date_year": "1905"}
    ).get_json()
    assert later["other_parent"] == 3 and later["surname"] == "Zupan"
    gap = client.get(
        endpoint, query_string={"relation": "child", "birth_date_year": "1895"}
    ).get_json()
    assert gap["other_parent"] is None and gap["surname"] == ""
    father = client.get(
        endpoint, query_string={"relation": "parent", "sex": "male"}
    ).get_json()
    assert father["surname"] == "Kovač"
    mother = client.get(
        endpoint, query_string={"relation": "parent", "sex": "female"}
    ).get_json()
    assert mother["surname"] == ""


def test_ambiguous_dates_and_earlier_death_do_not_guess(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    for name, sex in (("Ana", "female"), ("Boris", "male"), ("Cene", "male")):
        client.post(
            "/trees/1/people", data={"given_name": name, "sex": sex, "surname": name}
        )
    for spouse in ("2", "3"):
        client.post(
            "/trees/1/family",
            data={
                "action": "marriage",
                "first_id": "1",
                "second_id": spouse,
                "date_year": "1880",
            },
        )
    endpoint = "/trees/1/people/1/relative-defaults"
    assert (
        client.get(
            endpoint, query_string={"relation": "child", "birth_date_year": "1885"}
        ).get_json()["other_parent"]
        is None
    )
    client.post(
        "/trees/1/people/1/events", data={"event_type": "death", "date_year": "1890"}
    )
    assert (
        client.get(
            endpoint, query_string={"relation": "child", "birth_date_year": "1895"}
        ).get_json()["other_parent"]
        is None
    )
    assert (
        client.get(
            endpoint, query_string={"relation": "child", "birth_date_year": "1880"}
        ).get_json()["other_parent"]
        is None
    )
    manual = client.get(
        endpoint, query_string={"relation": "child", "other_parent": "3"}
    ).get_json()
    assert manual["surname"] == "Cene"


def test_known_divorce_ends_the_candidate_marriage(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    for name, sex in (("Ana", "female"), ("Boris", "male"), ("Cene", "male")):
        client.post("/trees/1/people", data={"given_name": name, "sex": sex})
    client.post(
        "/trees/1/family",
        data={
            "action": "marriage",
            "first_id": "1",
            "second_id": "2",
            "date_year": "1880",
            "divorced": "yes",
            "divorce_date_year": "1890",
        },
    )
    client.post(
        "/trees/1/family",
        data={
            "action": "marriage",
            "first_id": "1",
            "second_id": "3",
            "date_year": "1900",
        },
    )
    result = client.get(
        "/trees/1/people/1/relative-defaults",
        query_string={
            "relation": "child",
            "birth_date_year": "1905",
        },
    )
    assert result.get_json()["other_parent"] == 3
