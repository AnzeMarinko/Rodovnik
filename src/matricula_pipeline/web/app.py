"""Application factory and the first manual tree-entry routes."""

import json
import os
from pathlib import Path
from typing import cast

from flask import Flask, abort, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import NotFound

from ..dates import DATE_QUALIFIERS
from ..db import TreeNameError
from ..family import (
    SOURCE_KINDS,
    FamilyError,
    event_values,
    person_from_values,
    person_values,
)
from ..media import MediaRepository
from ..media_jobs import MediaJobs
from ..models import EVENT_TYPES, Person, PersonEvent, Tree
from ..tree_style import COLORS, ICONS
from .family_views import register_family
from .forms import (
    FormError,
    event_form,
    extra_rows,
    parse_event,
    parse_person,
    person_form,
)
from .media_views import register_media
from .recovery_views import register_recovery


def create_app(database_path: Path | None = None) -> Flask:
    app = Flask(__name__)

    @app.context_processor
    def tree_style_context() -> dict[str, object]:
        return {"tree_icons": ICONS, "tree_colors": COLORS}

    if database_path is None:
        database_path = (
            Path(os.environ.get("RODOVNIK_DATA_DIR", "data")) / "matricula.db"
        )
    repository = MediaRepository(database_path)
    repository.initialize_family()
    repository.initialize_media()
    max_bytes = int(os.environ.get("RODOVNIK_MAX_UPLOAD_BYTES", str(512 * 1024 * 1024)))
    app.config["MAX_CONTENT_LENGTH"] = 2 * max_bytes + 1024 * 1024
    media_jobs = MediaJobs(
        repository,
        max_bytes,
        float(os.environ.get("RODOVNIK_MAX_MEDIA_SECONDS", "7200")),
    )
    register_media(app, repository, media_jobs)
    render_family_graph = register_family(app, repository)
    app.config["DATABASE"] = str(repository.path)
    app.add_template_global(extra_rows, name="extra_rows")
    app.add_template_global(person_values, name="person_values")

    def load_tree(tree_id: int) -> Tree:
        tree = repository.get_tree(tree_id)
        if tree is None:
            abort(404)
        return tree

    def load_person(tree_id: int, person_id: int) -> Person:
        person = repository.get_person(tree_id, person_id)
        if person is None:
            abort(404)
        return person

    def load_event(tree_id: int, person_id: int, event_id: int) -> PersonEvent:
        event = repository.get_event(tree_id, person_id, event_id)
        if event is None:
            abort(404)
        return event

    def submitted_snapshot(form: MultiDict[str, str]) -> dict[str, object]:
        raw: object = json.loads(form.get("_snapshot", "{}"))
        if not isinstance(raw, dict):
            raise FamilyError("Ponovno odpri obrazec za urejanje.")
        return cast(dict[str, object], raw)

    def render_tree(
        tree: Tree,
        selected_person: Person | None = None,
        error: str | None = None,
        form: MultiDict[str, str] | None = None,
    ) -> str:
        people = repository.list_people(tree.id)
        focused = selected_person or (people[0] if people else None)
        return render_template(
            "tree.html",
            tree=tree,
            people=people,
            selected_person=selected_person,
            marriages=[
                m
                for m in repository.marriages(tree.id)
                if focused and focused.id in (m.first_id, m.second_id)
            ],
            sources=repository.sources(tree.id, focused.id) if focused else [],
            source_kinds=SOURCE_KINDS,
            family_people={p.id: p for p in people},
            warnings=family_warnings(tree.id),
            is_new_person=True,
            events=repository.list_events(tree.id, focused.id) if focused else [],
            error=error,
            form=form if form is not None else MultiDict(),
        )

    def family_warnings(tree_id: int) -> list[str]:
        return repository.chronology_warnings(tree_id)

    def render_event_editor(
        tree: Tree,
        person: Person,
        form: MultiDict[str, str],
        event: PersonEvent | None = None,
        error: str | None = None,
    ) -> str:
        return render_template(
            "event_form.html",
            tree=tree,
            person=person,
            form=form,
            event=event,
            error=error,
            event_types=EVENT_TYPES,
            date_qualifiers=DATE_QUALIFIERS,
            snapshot=event_values(event) if event else {},
        )

    @app.get("/")
    def index() -> str:
        return render_template("index.html", trees=repository.list_trees())

    @app.post("/trees")
    def create_tree() -> ResponseReturnValue:
        name = request.form.get("name", "").strip()
        try:
            tree = repository.create_tree(
                name,
                request.form.get("icon", "tree"),
                request.form.get("color", "green"),
            )
        except TreeNameError as error:
            return render_template(
                "index.html", trees=repository.list_trees(), error=str(error), name=name
            ), 400
        return redirect(url_for("tree_detail", tree_id=tree.id), code=303)

    @app.route("/trees/<int:tree_id>/rename", methods=["GET", "POST"])
    def rename_tree(tree_id: int) -> ResponseReturnValue:
        tree = load_tree(tree_id)
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            try:
                repository.rename_tree(
                    tree_id, name, request.form.get("icon"), request.form.get("color")
                )
            except TreeNameError as error:
                return render_template(
                    "tree_rename.html", tree=tree, error=str(error), name=name
                ), 400
            return redirect(url_for("index"), code=303)
        return render_template("tree_rename.html", tree=tree, name=tree.name)

    @app.route("/trees/<int:tree_id>/delete", methods=["GET", "POST"])
    def delete_tree(tree_id: int) -> ResponseReturnValue:
        tree = load_tree(tree_id)
        counts = repository.tree_counts(tree_id)
        if request.method == "POST":
            if request.form.get("confirmation", "") != "izbriši":
                error = "Za potrditev vpiši točno »izbriši«."
            elif any(
                request.form.get("confirm_" + key) != str(value)
                for key, value in counts.items()
            ):
                error = (
                    "Potrdi izbris vseh treh skupin. "
                    "Če se je število spremenilo, preveri nove podatke."
                )
            elif repository.delete_tree(tree_id, counts):
                return redirect(url_for("index"), code=303)
            else:
                counts = repository.tree_counts(tree_id)
                error = (
                    "Vsebina drevesa se je spremenila. "
                    "Preveri števila in znova potrdi izbris."
                )
            return render_template(
                "tree_delete.html", tree=tree, counts=counts, error=error
            ), 400
        return render_template("tree_delete.html", tree=tree, counts=counts)

    @app.get("/trees/<int:tree_id>")
    def tree_detail(tree_id: int) -> str:
        return render_tree(load_tree(tree_id))

    @app.post("/trees/<int:tree_id>/people")
    def create_person(tree_id: int) -> ResponseReturnValue:
        tree = load_tree(tree_id)
        form = request.form.copy()
        try:
            data = parse_person(form)
        except FormError as error:
            return render_tree(tree, error=str(error), form=form), 400
        person_id = repository.create_person(tree.id, data)
        return redirect(
            url_for("person_detail", tree_id=tree.id, person_id=person_id), code=303
        )

    @app.get("/trees/<int:tree_id>/people/<int:person_id>")
    def person_detail(tree_id: int, person_id: int) -> str:
        tree = load_tree(tree_id)
        load_person(tree.id, person_id)
        return render_family_graph(tree.id)

    @app.route(
        "/trees/<int:tree_id>/people/<int:person_id>/edit", methods=["GET", "POST"]
    )
    def edit_person(tree_id: int, person_id: int) -> ResponseReturnValue:
        tree = load_tree(tree_id)
        person = load_person(tree.id, person_id)
        error = None
        form = person_form(person)
        if request.method == "POST":
            form = request.form.copy()
            try:
                data = parse_person(form)
            except FormError as invalid:
                error = str(invalid)
            else:
                try:
                    snapshot = submitted_snapshot(form)
                    saved, merged, current = repository.save_profile(
                        tree.id, person.id, data, snapshot
                    )
                except (FamilyError, json.JSONDecodeError) as invalid:
                    return render_template(
                        "person_form.html",
                        tree=tree,
                        person=person,
                        form=form,
                        error=str(invalid),
                        snapshot=person_values(person),
                    ), 400
                if not saved:
                    form = person_form(person_from_values(merged))
                    message = (
                        "Konflikt. Podatek je medtem spremenila druga naprava. "
                        "Pred shranjevanjem primerjaj vrednosti in uskladi obrazec."
                    )
                    return render_template(
                        "person_form.html",
                        tree=tree,
                        person=person,
                        form=form,
                        error=message,
                        comparison=current,
                        snapshot=current,
                    ), 409
                return redirect(
                    url_for("person_detail", tree_id=tree.id, person_id=person.id),
                    code=303,
                )
        return render_template(
            "person_form.html",
            tree=tree,
            person=person,
            form=form,
            error=error,
            snapshot=person_values(person),
        ), 400 if error else 200

    @app.get("/trees/<int:tree_id>/people/<int:person_id>/events/new")
    def new_event(tree_id: int, person_id: int) -> str:
        tree = load_tree(tree_id)
        person = load_person(tree.id, person_id)
        return render_event_editor(
            tree, person, MultiDict({"event_type": "birth", "date_qualifier": "exact"})
        )

    @app.post("/trees/<int:tree_id>/people/<int:person_id>/events")
    def create_event(tree_id: int, person_id: int) -> ResponseReturnValue:
        tree = load_tree(tree_id)
        person = load_person(tree.id, person_id)
        form = request.form.copy()
        try:
            data = parse_event(form)
        except FormError as error:
            return render_event_editor(tree, person, form, error=str(error)), 400
        event_id = repository.create_event(tree.id, person.id, data)
        return redirect(
            url_for(
                "person_detail",
                tree_id=tree.id,
                person_id=person.id,
                _anchor=f"event-{event_id}",
            ),
            code=303,
        )

    @app.get("/trees/<int:tree_id>/people/<int:person_id>/events/<int:event_id>/edit")
    def edit_event(tree_id: int, person_id: int, event_id: int) -> str:
        tree = load_tree(tree_id)
        person = load_person(tree.id, person_id)
        event = load_event(tree.id, person.id, event_id)
        return render_event_editor(tree, person, event_form(event), event)

    @app.post("/trees/<int:tree_id>/people/<int:person_id>/events/<int:event_id>")
    def update_event(
        tree_id: int, person_id: int, event_id: int
    ) -> ResponseReturnValue:
        tree = load_tree(tree_id)
        person = load_person(tree.id, person_id)
        event = load_event(tree.id, person.id, event_id)
        form = request.form.copy()
        try:
            data = parse_event(form)
        except FormError as error:
            return render_event_editor(tree, person, form, event, str(error)), 400
        try:
            snapshot = submitted_snapshot(form)
            saved, _merged, _current = repository.save_event_conditional(
                tree.id, person.id, event.id, data, snapshot
            )
        except (FamilyError, json.JSONDecodeError) as invalid:
            return render_event_editor(tree, person, form, event, str(invalid)), 400
        if not saved:
            return render_event_editor(
                tree,
                person,
                form,
                event,
                "Konflikt: dogodek je medtem spremenila druga naprava. "
                "Ponovno odpri dogodek, primerjaj podatke in uskladi vrednosti.",
            ), 409
        return redirect(
            url_for(
                "person_detail",
                tree_id=tree.id,
                person_id=person.id,
                _anchor=f"event-{event.id}",
            ),
            code=303,
        )

    @app.errorhandler(404)
    def not_found(_error: NotFound) -> tuple[str, int]:
        return render_template("not_found.html"), 404

    register_recovery(app, repository)
    return app
