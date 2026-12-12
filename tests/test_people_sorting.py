"""People sorting keeps unknown dates last and preserves tree/search scope."""

from pathlib import Path

from matricula_pipeline import create_app


def test_people_sorting_dates_unknowns_and_search(tmp_path: Path) -> None:
    client = create_app(tmp_path / "tree.db").test_client()
    client.post("/trees", data={"name": "Drevo"})
    for given, surname, birth, death in (
        ("Ana", "Zupan", "1900", "1970"),
        ("Boris", "Černe", "1880", "1960"),
        ("Cene", "Cankar", "", ""),
    ):
        client.post(
            "/trees/1/people",
            data={
                "given_name": given,
                "surname": surname,
                "sex": "male",
                "birth_date_year": birth,
                "death_date_year": death,
            },
        )

    def names(sort: str, direction: str, query: str = "") -> list[str]:
        page = client.get(
            "/trees/1/people",
            query_string={
                "sort": sort,
                "direction": direction,
                "q": query,
            },
        ).get_data(as_text=True)
        body = page.split("<tbody>")[1].split("</tbody>")[0]
        return sorted(
            [
                name
                for name in ("Ana Zupan", "Boris Černe", "Cene Cankar")
                if name in body
            ],
            key=body.index,
        )

    assert names("surname", "asc") == ["Cene Cankar", "Boris Černe", "Ana Zupan"]
    assert names("surname", "desc") == ["Ana Zupan", "Boris Černe", "Cene Cankar"]
    for field in ("birth", "death"):
        assert names(field, "asc") == ["Boris Černe", "Ana Zupan", "Cene Cankar"]
        assert names(field, "desc") == ["Ana Zupan", "Boris Černe", "Cene Cankar"]
    assert names("birth", "desc", "Černe") == ["Boris Černe"]
