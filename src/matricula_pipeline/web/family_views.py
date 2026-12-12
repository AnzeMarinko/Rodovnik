"""Family, evidence, graph and conditional-save web interactions."""

from collections.abc import Callable
from typing import cast

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from werkzeug.datastructures import MultiDict

from ..dates import InvalidDate
from ..family import (
    KINDS,
    SOURCE_KINDS,
    FamilyError,
    event_values,
    person_values,
)
from ..media import MediaRepository
from .forms import (
    FormError,
    event_form,
    parse_date,
    parse_event,
    parse_person,
    person_form,
)


def register_family(app: Flask, repository: MediaRepository) -> Callable[[int], str]:
    def tree_or_404(tree_id: int):
        tree = repository.get_tree(tree_id)
        if tree is None:
            abort(404)
        return tree

    def context(tree_id: int) -> dict[str, object]:
        return dict(
            tree=tree_or_404(tree_id),
            people=repository.list_people(tree_id),
            links=repository.links(tree_id),
            marriages=repository.marriages(tree_id),
            sources=repository.sources(tree_id),
            citations=repository.citations(tree_id),
            media_items=repository.items(tree_id),
            profiles=repository.profiles(tree_id),
            warnings=repository.chronology_warnings(tree_id),
            events=[
                e
                for p in repository.list_people(tree_id)
                for e in repository.list_events(tree_id, p.id)
            ],
            kinds=KINDS,
            source_kinds=SOURCE_KINDS,
        )

    @app.route("/trees/<int:tree_id>/family", methods=["GET", "POST"])
    def family_editor(tree_id: int) -> ResponseReturnValue:
        values = context(tree_id)
        error = None
        if request.method == "POST":
            f = request.form
            try:
                if f.get("action") == "relationship":
                    repository.add_link(
                        tree_id,
                        int(f.get("parent_id", "")),
                        int(f.get("child_id", "")),
                        f.get("kind", ""),
                    )
                elif f.get("action") == "marriage":
                    divorced = f.get("divorced") == "yes"
                    end = MultiDict(
                        (k.removeprefix("divorce_"), v)
                        for k, v in f.items()
                        if k.startswith("divorce_")
                    )
                    repository.save_marriage(
                        tree_id,
                        int(f.get("first_id", "")),
                        int(f.get("second_id", "")),
                        parse_date(f.copy()),
                        f.get("place", "").strip(),
                        f.get("description", "").strip(),
                        divorced,
                        parse_date(end) if divorced else None,
                    )
                elif f.get("action") == "source":
                    repository.save_source(
                        tree_id,
                        {
                            k: f.get(k, "").strip()
                            for k in (
                                "title",
                                "kind",
                                "parish",
                                "book",
                                "page",
                                "url",
                                "crop_path",
                                "note",
                            )
                        },
                        [int(v) for v in f.getlist("person_ids")],
                        (
                            f.get("extra_field", "").strip()
                            or f.get("field", "")
                            or ("birth" if f.get("kind") == "baptism" else "")
                        ),
                        int(f["event_id"]) if f.get("event_id") else None,
                        int(f["marriage_id"]) if f.get("marriage_id") else None,
                        int(f["source_id"]) if f.get("source_id") else None,
                    )
                else:
                    raise FamilyError("Izberi veljavno dejanje.")
            except (FamilyError, InvalidDate, FormError, ValueError) as invalid:
                if f.get("focus", type=int):
                    return family_graph(tree_id, str(invalid), f.copy()), 400
                error = str(invalid)
            else:
                if f.get("focus"):
                    return redirect(
                        url_for(
                            "family_graph",
                            tree_id=tree_id,
                            focus=int(f["focus"]),
                            mode="edit",
                        ),
                        code=303,
                    )
                return redirect(url_for("family_editor", tree_id=tree_id), code=303)
        return render_template(
            "family.html", **values, error=error, form=request.form
        ), 400 if error else 200

    @app.get("/trees/<int:tree_id>/people/<int:person_id>/relative-defaults")
    def relative_defaults(tree_id: int, person_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        if repository.get_person(tree_id, person_id) is None:
            abort(404)
        try:
            birth_form = MultiDict(
                (key.removeprefix("birth_"), value)
                for key, value in request.args.items()
                if key.startswith("birth_")
            )
            return jsonify(
                repository.relative_defaults(
                    tree_id,
                    person_id,
                    request.args.get("relation", ""),
                    request.args.get("sex", ""),
                    parse_date(birth_form),
                    int(request.args["other_parent"])
                    if request.args.get("other_parent")
                    else None,
                )
            )
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.post("/trees/<int:tree_id>/people/<int:person_id>/relatives")
    def add_relative(tree_id: int, person_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        if repository.get_person(tree_id, person_id) is None:
            abort(404)
        form = request.form.copy()
        try:
            existing = int(form["existing_id"]) if form.get("existing_id") else None
            relative = repository.create_relative(
                tree_id,
                person_id,
                form.get("relation", ""),
                None if existing else parse_person(form),
                int(form["other_parent"]) if form.get("other_parent") else None,
                existing,
                parse_date(form),
                form.get("place", ""),
                form.get("marriage_description", ""),
                form.get("kind", "biological"),
            )
        except (ValueError, FormError) as error:
            return family_graph(tree_id, str(error), form), 400
        return redirect(
            url_for("family_graph", tree_id=tree_id, focus=relative, mode="edit"),
            code=303,
        )

    @app.post("/trees/<int:tree_id>/people/<int:person_id>/events/inline")
    def add_inline_event(tree_id: int, person_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        if repository.get_person(tree_id, person_id) is None:
            abort(404)
        try:
            repository.create_event(
                tree_id, person_id, parse_event(request.form.copy())
            )
        except FormError as error:
            return family_graph(tree_id, str(error), request.form.copy()), 400
        return redirect(
            url_for("family_graph", tree_id=tree_id, focus=person_id, mode="edit"),
            code=303,
        )

    @app.get("/trees/<int:tree_id>/people")
    def people_table(tree_id: int) -> str:
        values = context(tree_id)
        query = request.args.get("q", "").strip().casefold()
        all_people = repository.list_people(tree_id)
        values["all_people"] = {p.id: p for p in all_people}
        events_by_person = {
            p.id: repository.list_events(tree_id, p.id) for p in all_people
        }
        values["events_by_person"] = events_by_person
        filtered = [
            p
            for p in repository.list_people(tree_id)
            if query
            in " ".join(
                (p.display_name, *p.name_variants, p.occupation, p.residence)
            ).casefold()
        ]
        sort = request.args.get("sort", "surname")
        direction = request.args.get("direction", "asc")
        if sort not in {"surname", "birth", "death"}:
            sort = "surname"
        if direction not in {"asc", "desc"}:
            direction = "asc"

        def name_key(text: str) -> str:
            return text.casefold().translate(
                str.maketrans(
                    {
                        "č": "c{",
                        "š": "s{",
                        "ž": "z{",
                    }
                )
            )

        filtered.sort(key=lambda p: (name_key(p.surname), name_key(p.given_name), p.id))
        if sort == "surname":
            if direction == "desc":
                filtered.reverse()
        else:
            date_keys: dict[int, tuple[int, int, int]] = {}
            for person in filtered:
                event_date = next(
                    (
                        e.date
                        for e in events_by_person[person.id]
                        if e.event_type == sort and e.date
                    ),
                    None,
                )
                if event_date:
                    date_keys[person.id] = (
                        event_date.start.year,
                        event_date.start.month or 0,
                        event_date.start.day or 0,
                    )
            dated = [p for p in filtered if p.id in date_keys]
            unknown = [p for p in filtered if p.id not in date_keys]
            dated.sort(key=lambda p: date_keys[p.id], reverse=direction == "desc")
            filtered = dated + unknown
        values["people"] = filtered
        return render_template(
            "people.html",
            **values,
            query=request.args.get("q", ""),
            sort=sort,
            direction=direction,
        )

    @app.get("/trees/<int:tree_id>/graph")
    def family_graph(
        tree_id: int,
        error: str | None = None,
        relative_form: MultiDict[str, str] | None = None,
    ) -> str:
        values = context(tree_id)
        people = repository.list_people(tree_id)
        links = repository.links(tree_id)
        marriages = repository.marriages(tree_id)
        try:
            focus = int(
                request.args.get(
                    "focus",
                    (request.view_args or {}).get(
                        "person_id",
                        request.form.get("focus", type=int)
                        or (people[0].id if people else 0),
                    ),
                )
            )
            depth = min(8, max(1, int(request.args.get("depth", "2"))))
        except ValueError:
            abort(400)
        known = {p.id for p in people}
        if focus not in known and people:
            abort(404)
        marriage_id = request.args.get("marriage", type=int)
        selected_marriage = next((m for m in marriages if m.id == marriage_id), None)
        if marriage_id is not None and selected_marriage is None:
            abort(404)
        if selected_marriage and focus not in (
            selected_marriage.first_id,
            selected_marriage.second_id,
        ):
            focus = selected_marriage.first_id or selected_marriage.second_id or 0
        editing = (
            request.args.get("mode") == "edit"
            or bool(error)
            or request.args.get("panel") in {"relative", "source"}
        )
        selected: set[int] = {focus} if people else set()
        front = set(selected)
        levels = {focus: 0}
        for _ in range(depth):
            upcoming: set[int] = set()
            for link in links:
                if link.parent_id in front and link.child_id not in selected:
                    upcoming.add(link.child_id)
                    levels.setdefault(link.child_id, levels[link.parent_id] + 1)
                if link.child_id in front and link.parent_id not in selected:
                    upcoming.add(link.parent_id)
                    levels.setdefault(link.parent_id, levels[link.child_id] - 1)
            for marriage in marriages:
                for a, b in (
                    (marriage.first_id, marriage.second_id),
                    (marriage.second_id, marriage.first_id),
                ):
                    if a in front and b is not None and b not in selected:
                        upcoming.add(b)
                        levels.setdefault(b, levels[a])
            selected.update(upcoming)
            front = upcoming
            if len(selected) > 250:
                break
        limited = len(selected) > 250
        if limited:
            selected = {focus, *sorted(selected - {focus})[:249]}
        grouped: dict[int, list[int]] = {}
        for pid in sorted(selected):
            grouped.setdefault(levels[pid], []).append(pid)
        positions: dict[int | None, tuple[int, int]] = {
            pid: (30 + index * 250, 30 + (level - min(grouped, default=0)) * 150)
            for level, ids in grouped.items()
            for index, pid in enumerate(ids)
        }
        nodes = [
            dict(person=p, x=positions[p.id][0], y=positions[p.id][1])
            for p in people
            if p.id in positions
        ]
        edges = [
            dict(
                x1=positions[link.parent_id][0] + 95,
                y1=positions[link.parent_id][1] + 70,
                x2=positions[link.child_id][0] + 95,
                y2=positions[link.child_id][1],
                kind=link.kind,
                label=KINDS[link.kind],
            )
            for link in links
            if link.parent_id in positions and link.child_id in positions
        ]
        unions = [
            dict(
                x1=positions[m.first_id][0] + 95,
                y1=positions[m.first_id][1] + 35,
                x2=positions[m.second_id][0] + 95,
                y2=positions[m.second_id][1] + 35,
                label="Ločen zakon" if m.divorced else "Poroka",
                label_width=max(
                    34, abs(positions[m.first_id][0] - positions[m.second_id][0]) - 206
                ),
                id=m.id,
                first_id=m.first_id,
                date_label=m.date.display
                if m.date
                else "Datum ni znan"
                if editing
                else "",
                year_label=(
                    {
                        "exact": "",
                        "about": "okoli ",
                        "before": "pred ",
                        "after": "po ",
                        "range": "",
                    }[m.date.qualifier]
                    + str(m.date.start.year)
                    + (
                        "–" + str(m.date.end.year)
                        if m.date.end and m.date.end.year != m.date.start.year
                        else ""
                    )
                )
                if m.date
                else "?"
                if editing
                else "",
            )
            for m in marriages
            if m.first_id in positions and m.second_id in positions
        ]
        selected_person = repository.get_person(tree_id, focus)
        selected_events = repository.list_events(tree_id, focus)
        opposite = (
            "male" if selected_person and selected_person.sex == "female" else "female"
        )
        spouse_ids = {
            m.second_id if m.first_id == focus else m.first_id
            for m in marriages
            if focus in (m.first_id, m.second_id)
        }
        dates = {
            p.id: {
                e.event_type: e.date.display if e.date else ""
                for e in repository.list_events(tree_id, p.id)
            }
            for p in people
        }
        return render_template(
            "graph.html",
            **values,
            nodes=nodes,
            edges=edges,
            unions=unions,
            focus=focus,
            selected_person=selected_person,
            selected_marriage=selected_marriage,
            editing=editing,
            mode="edit" if editing else "view",
            selected_events=selected_events,
            dates=dates,
            form=person_form(selected_person) if selected_person else MultiDict(),
            snapshot=person_values(selected_person) if selected_person else {},
            event_forms={e.id: event_form(e) for e in selected_events},
            event_snapshots={e.id: event_values(e) for e in selected_events},
            spouse_ids=spouse_ids,
            opposite=opposite,
            panel=request.args.get(
                "panel", "source" if request.form.get("action") == "source" else ""
            ),
            error=error,
            relative_form=relative_form or MultiDict(),
            selected_marriages=[
                m for m in marriages if focus in (m.first_id, m.second_id)
            ],
            depth=depth,
            width=max((x + 220 for x, _y in positions.values()), default=600),
            height=max((y + 100 for _x, y in positions.values()), default=200),
            limited=limited,
        )

    @app.route(
        "/trees/<int:tree_id>/people/<int:person_id>/fields", methods=["GET", "PATCH"]
    )
    def person_fields(tree_id: int, person_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        if repository.get_person(tree_id, person_id) is None:
            abort(404)
        if request.method == "GET":
            return jsonify(repository.person_snapshot(tree_id, person_id))
        return patch(tree_id, "person", person_id, person_id)

    @app.patch(
        "/trees/<int:tree_id>/people/<int:person_id>/events/<int:event_id>/fields"
    )
    def event_fields(
        tree_id: int, person_id: int, event_id: int
    ) -> ResponseReturnValue:
        tree_or_404(tree_id)
        if repository.get_event(tree_id, person_id, event_id) is None:
            abort(404)
        return patch(tree_id, "event", event_id, person_id)

    @app.patch("/trees/<int:tree_id>/<entity>/<int:record_id>/fields")
    def record_fields(tree_id: int, entity: str, record_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        if entity not in {"sources", "marriages"}:
            abort(404)
        return patch(
            tree_id, "source" if entity == "sources" else "marriage", record_id, None
        )

    def patch(
        tree_id: int, entity: str, record_id: int, person_id: int | None
    ) -> ResponseReturnValue:
        raw_data: object = request.get_json()
        if not isinstance(raw_data, dict):
            return jsonify(error="Neveljavna zahteva."), 400
        data = cast(dict[str, object], raw_data)
        if not {"field", "expected", "value"} <= data.keys():
            return jsonify(error="Neveljavna zahteva."), 400
        try:
            saved, current = repository.patch_field(
                tree_id,
                entity,
                record_id,
                person_id,
                str(data["field"]),
                data["expected"],
                data["value"],
            )
        except (FamilyError, InvalidDate) as error:
            return jsonify(error=str(error)), 400
        if not saved:
            return jsonify(
                current=current,
                expected=data["expected"],
                proposed=data["value"],
                field=data["field"],
            ), 409
        return jsonify(value=current, before=data["expected"], field=data["field"])

    return lambda tree_id: family_graph(tree_id)
