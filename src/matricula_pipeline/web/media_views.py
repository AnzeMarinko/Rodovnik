"""Upload, playback, profile crop and material lifecycle routes."""

import io
from typing import cast

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask.typing import ResponseReturnValue

from ..media import MediaRepository
from ..media_jobs import MediaJobs
from ..normalization import MediaError


def register_media(app: Flask, repository: MediaRepository, jobs: MediaJobs) -> None:
    def tree_or_404(tree_id: int) -> None:
        if repository.get_tree(tree_id) is None:
            abort(404)

    def item_or_404(tree_id: int, media_id: str) -> dict[str, object]:
        tree_or_404(tree_id)
        item = repository.item(tree_id, media_id)
        if item is None:
            abort(404)
        return item

    @app.errorhandler(MediaError)
    def media_error(error: MediaError) -> ResponseReturnValue:
        return jsonify(error=str(error)), 400

    @app.post("/trees/<int:tree_id>/media/uploads")
    def media_upload(tree_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        if "file" not in request.files:
            raise MediaError("Izberi datoteko.")
        try:
            links = [
                ("person", int(value)) for value in request.form.getlist("person_ids")
            ]
            for kind in ("marriage", "source"):
                if request.form.get(kind + "_id"):
                    links.append((kind, int(request.form[kind + "_id"])))
            replace = request.form.get("replace_id", "")
            item = item_or_404(tree_id, replace) if replace else None
            payload: dict[str, object] = {
                "title": request.form.get("title", "").strip()
                or request.files["file"].filename
                or "Gradivo",
                "description": request.form.get("description", "").strip(),
                "date_text": request.form.get("date_text", "").strip(),
                "links": links,
                "replace_id": replace,
                "expected_version": int(
                    request.form.get(
                        "expected_version", str(item["version"] if item else 0)
                    )
                ),
            }
        except ValueError as error:
            raise MediaError(
                "Izberi veljavne povezave in različico gradiva."
            ) from error
        job_id = jobs.upload(tree_id, request.files["file"], payload)
        location = url_for("media_job", tree_id=tree_id, job_id=job_id)
        return jsonify(job_url=location, job_id=job_id), 202, {"Location": location}

    @app.get("/trees/<int:tree_id>/media/jobs/<job_id>")
    def media_job(tree_id: int, job_id: str) -> ResponseReturnValue:
        tree_or_404(tree_id)
        job = repository.job(tree_id, job_id)
        if job is None:
            abort(404)
        return jsonify(
            status=job["status"], error=job["error"], media_id=job["media_id"]
        )

    @app.post("/trees/<int:tree_id>/media/jobs/<job_id>/cancel")
    def media_cancel(tree_id: int, job_id: str) -> ResponseReturnValue:
        tree_or_404(tree_id)
        job = repository.job(tree_id, job_id)
        if job is None:
            abort(404)
        if job["status"] == "ready":
            return jsonify(
                error="Datoteka je že shranjena. Odstrani jo v Gradivih."
            ), 409
        if not repository.job_status(job_id, "cancelled"):
            return jsonify(error="Obdelava se je že zaključila. Preveri gradivo."), 409
        return jsonify(status="cancelled")

    @app.get("/trees/<int:tree_id>/media")
    def media_library(tree_id: int) -> str:
        tree_or_404(tree_id)
        trash = request.args.get("trash") == "1"
        items = repository.items(tree_id, "trash" if trash else "active")
        query = request.args.get("q", "").strip().casefold()
        kind = request.args.get("kind", "")
        selected = [
            item
            for item in items
            if query in (str(item["title"]) + " " + str(item["description"])).casefold()
            and (not kind or item["kind"] == kind)
            and (request.args.get("unlinked") != "1" or not item["links"])
            and (request.args.get("incomplete") != "1" or item["incomplete"])
        ]
        return render_template(
            "media_library.html",
            tree=repository.get_tree(tree_id),
            media_items=selected,
            people=repository.list_people(tree_id),
            marriages=repository.marriages(tree_id),
            sources=repository.sources(tree_id),
            trash=trash,
        )

    @app.get("/trees/<int:tree_id>/media/<media_id>/file")
    def media_file(tree_id: int, media_id: str) -> ResponseReturnValue:
        item = item_or_404(tree_id, media_id)
        if item["state"] != "active":
            abort(404)
        try:
            response = send_file(
                repository.file_path(item),
                mimetype=cast(str, item["mime"]),
                as_attachment=request.args.get("download") == "1",
                download_name=str(item["title"]) + repository.file_path(item).suffix,
                conditional=True,
            )
        except FileNotFoundError:
            abort(404)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "sandbox; default-src 'none'; media-src 'self'; style-src 'unsafe-inline'"
        )
        return response

    @app.get("/trees/<int:tree_id>/media/<media_id>/preview")
    def media_preview(tree_id: int, media_id: str) -> str:
        item = item_or_404(tree_id, media_id)
        if item["state"] != "active":
            abort(404)
        return render_template(
            "media_preview.html", tree=repository.get_tree(tree_id), item=item
        )

    @app.get("/trees/<int:tree_id>/media/<media_id>")
    def media_detail(tree_id: int, media_id: str) -> str:
        item = item_or_404(tree_id, media_id)
        if item["state"] != "active":
            abort(404)
        enriched = next(
            (i for i in repository.items(tree_id) if i["id"] == media_id), None
        )
        if enriched is None:
            abort(404)
        return render_template(
            "media_detail.html",
            tree=repository.get_tree(tree_id),
            item=enriched,
            people=repository.list_people(tree_id),
            marriages=repository.marriages(tree_id),
            sources=repository.sources(tree_id),
            profiles=repository.profile_selections(tree_id),
        )

    @app.post("/trees/<int:tree_id>/media/<media_id>/edit")
    def media_edit(tree_id: int, media_id: str) -> ResponseReturnValue:
        item_or_404(tree_id, media_id)
        try:
            links = [("person", int(v)) for v in request.form.getlist("person_ids")]
            for kind in ("marriage", "source"):
                links += [(kind, int(v)) for v in request.form.getlist(kind + "_ids")]
            saved = repository.edit_item(
                tree_id,
                media_id,
                int(request.form["expected_version"]),
                {
                    k: request.form.get(k, "").strip()
                    for k in ("title", "description", "date_text")
                },
                links,
            )
        except ValueError as error:
            raise MediaError(str(error)) from error
        if not saved:
            return jsonify(
                error="Gradivo je bilo medtem spremenjeno. Osveži in primerjaj podatke."
            ), 409
        return redirect(
            url_for("media_detail", tree_id=tree_id, media_id=media_id), code=303
        )

    @app.post("/trees/<int:tree_id>/media/<media_id>/unlink")
    def media_unlink(tree_id: int, media_id: str) -> ResponseReturnValue:
        item_or_404(tree_id, media_id)
        raw: object = request.get_json()
        if not isinstance(raw, dict):
            raise MediaError("Izberi povezavo za odstranitev.")
        data = cast(dict[str, object], raw)
        if data.get("kind") not in {"person", "marriage", "source"} or not isinstance(
            data.get("target_id"), int
        ):
            raise MediaError("Izberi veljavno povezavo.")
        repository.unlink(
            tree_id, media_id, str(data.get("kind")), int(cast(int, data["target_id"]))
        )
        return jsonify(before=data, after=None)

    @app.route("/trees/<int:tree_id>/media/<media_id>/trash", methods=["GET", "POST"])
    def media_trash(tree_id: int, media_id: str) -> ResponseReturnValue:
        item = item_or_404(tree_id, media_id)
        if request.method == "POST":
            if (
                request.form.get("confirm") != "yes"
                or request.form.get("expected") != "active"
            ):
                raise MediaError("Potrdi premik aktivnega gradiva v koš.")
            version = (
                int(request.form["version"]) if request.form.get("version") else None
            )
            if not repository.transition(
                tree_id, media_id, request.form.get("expected", ""), "trash", version
            ):
                return jsonify(
                    error="Gradivo se je spremenilo. Ponovno preglej posledice."
                ), 409
            if request.headers.get("Accept") == "application/json":
                return jsonify(before="active", after="trash", media_id=media_id)
            return redirect(url_for("media_library", tree_id=tree_id), code=303)
        enriched = next(
            (
                i
                for i in repository.items(tree_id, cast(str, item["state"]))
                if i["id"] == media_id
            ),
            None,
        )
        if enriched is None:
            abort(404)
        return render_template(
            "media_confirm.html",
            tree=repository.get_tree(tree_id),
            item=enriched,
            empty=False,
            people=repository.list_people(tree_id),
            sources=repository.sources(tree_id),
            marriages=repository.marriages(tree_id),
        )

    @app.post("/trees/<int:tree_id>/media/<media_id>/restore")
    def media_restore(tree_id: int, media_id: str) -> ResponseReturnValue:
        item_or_404(tree_id, media_id)
        raw: object = request.get_json()
        if not isinstance(raw, dict):
            raise MediaError("Potrdi obnovitev gradiva iz koša.")
        data = cast(dict[str, object], raw)
        if data.get("expected") != "trash":
            raise MediaError("Obnoviš lahko samo gradivo iz koša.")
        if not repository.transition(
            tree_id, media_id, str(data.get("expected")), "active"
        ):
            return jsonify(error="Stanje gradiva se je spremenilo."), 409
        return jsonify(before="trash", after="active", media_id=media_id)

    @app.route("/trees/<int:tree_id>/media/trash/empty", methods=["GET", "POST"])
    def media_empty(tree_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        if request.method == "GET":
            return render_template(
                "media_confirm.html",
                tree=repository.get_tree(tree_id),
                empty=True,
                media_items=repository.items(tree_id, "trash"),
            )
        if request.form.get("confirm") != "yes":
            raise MediaError("Potrdi trajno praznjenje koša.")
        expected = (
            set(request.form.getlist("media_ids"))
            if "snapshot" in request.form
            else None
        )
        if not repository.empty_trash(tree_id, expected):
            return jsonify(
                error="Vsebina koša se je spremenila. Ponovno preglej seznam."
            ), 409
        return redirect(url_for("media_library", tree_id=tree_id, trash=1), code=303)

    @app.post("/trees/<int:tree_id>/people/<int:person_id>/profile")
    def set_profile(tree_id: int, person_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        raw: object = request.get_json()
        if not isinstance(raw, dict):
            raise MediaError("Izberi sliko in kvadratni izrez.")
        data = cast(dict[str, object], raw)
        saved, value = repository.set_profile(
            tree_id, person_id, data, data.get("expected")
        )
        if not saved:
            return jsonify(
                current=value,
                error="Profilna izbira se je spremenila. Osveži in primerjaj izrez.",
            ), 409
        return jsonify(before=data.get("expected"), after=value)

    @app.get("/trees/<int:tree_id>/people/<int:person_id>/profile/image")
    def profile_image(tree_id: int, person_id: int) -> ResponseReturnValue:
        tree_or_404(tree_id)
        try:
            data = repository.profile_image(
                tree_id, person_id, request.args.get("size") != "full"
            )
        except (MediaError, FileNotFoundError):
            abort(404)
        return send_file(io.BytesIO(data), mimetype="image/jpeg", max_age=0)
