"""Translate manual form inputs into validated person and event values."""

from itertools import zip_longest

from werkzeug.datastructures import MultiDict

from ..dates import (
    DATE_QUALIFIERS,
    GenealogicalDate,
    InvalidDate,
    PartialDate,
)
from ..models import EVENT_TYPES, EventData, ExtraField, PersonData


class FormError(ValueError):
    """A manual input needs correction before the complete record can be saved."""


def extra_rows(form: MultiDict[str, str]) -> list[tuple[str, str]]:
    return list(
        zip_longest(
            form.getlist("extra_label"), form.getlist("extra_value"), fillvalue=""
        )
    ) or [("", "")]


def parse_extra_fields(form: MultiDict[str, str]) -> tuple[ExtraField, ...]:
    fields: list[ExtraField] = []
    for label, value in extra_rows(form):
        label, value = label.strip(), value.strip()
        if not label and not value:
            continue
        if not label or not value:
            raise FormError("Vsak dodatni podatek potrebuje naziv in vrednost.")
        fields.append(ExtraField(label, value))
    return tuple(fields)


def parse_person(form: MultiDict[str, str]) -> PersonData:
    given_name = form.get("given_name", "").strip()
    surname = form.get("surname", "").strip()
    if not given_name and not surname:
        raise FormError("Vnesi vsaj ime ali priimek.")
    sex = form.get("sex", "")
    if sex not in {"male", "female"}:
        raise FormError("Izberi spol: moški ali ženski.")
    initial_events: list[EventData] = []
    for kind in ("birth", "death"):
        values = MultiDict(
            (key.removeprefix(kind + "_"), value)
            for key, value in form.items()
            if key.startswith(kind + "_")
        )
        if (
            any(
                value.strip()
                for key, value in values.items()
                if key != "date_qualifier"
            )
            or values.get("date_qualifier", "exact") != "exact"
        ):
            values["event_type"] = kind
            initial_events.append(parse_event(values))
    return PersonData(
        sex=sex,
        occupation=form.get("occupation", "").strip(),
        residence=form.get("residence", "").strip(),
        initial_events=tuple(initial_events),
        given_name=given_name,
        surname=surname,
        description=form.get("description", "").strip(),
        preferred_name=form.get("preferred_name", "").strip(),
        name_variants=tuple(
            line.strip()
            for line in form.get("name_variants", "").splitlines()
            if line.strip()
        ),
        extra_fields=parse_extra_fields(form),
    )


def _partial_date(form: MultiDict[str, str], prefix: str) -> PartialDate | None:
    values = [form.get(prefix + part, "").strip() for part in ("year", "month", "day")]
    if not any(values):
        return None
    if not values[0]:
        raise InvalidDate("Za datum vnesi vsaj leto.")
    try:
        year = int(values[0])
        month = int(values[1]) if values[1] else None
        day = int(values[2]) if values[2] else None
    except ValueError as error:
        raise InvalidDate("Leto, mesec in dan vnesi s celimi številkami.") from error
    return PartialDate(year, month, day)


def parse_date(form: MultiDict[str, str]) -> GenealogicalDate | None:
    qualifier = form.get("date_qualifier", "exact")
    if qualifier not in DATE_QUALIFIERS:
        raise InvalidDate("Izberi veljavno vrsto datuma.")
    start = _partial_date(form, "date_")
    end = _partial_date(form, "date_end_")
    if start is None:
        if qualifier != "exact" or end is not None:
            raise InvalidDate("Za izbrano vrsto vnesi začetni datum.")
        return None
    return GenealogicalDate(start, qualifier, end)


def parse_event(form: MultiDict[str, str]) -> EventData:
    event_type = form.get("event_type", "")
    if event_type not in EVENT_TYPES:
        raise FormError("Izberi rojstvo ali smrt.")
    try:
        event_date = parse_date(form)
    except InvalidDate as error:
        raise FormError(str(error)) from error
    return EventData(
        event_type=event_type,
        date=event_date,
        place=form.get("place", "").strip(),
        description=form.get("description", "").strip(),
        extra_fields=parse_extra_fields(form),
    )


def person_form(person: PersonData) -> MultiDict[str, str]:
    form = MultiDict(
        {
            "sex": person.sex,
            "occupation": person.occupation,
            "residence": person.residence,
            "given_name": person.given_name,
            "surname": person.surname,
            "description": person.description,
            "preferred_name": person.preferred_name,
            "name_variants": "\n".join(person.name_variants),
        }
    )
    for field in person.extra_fields:
        form.add("extra_label", field.label)
        form.add("extra_value", field.value)
    return form


def event_form(event: EventData) -> MultiDict[str, str]:
    form = MultiDict(
        {
            "event_type": event.event_type,
            "place": event.place,
            "description": event.description,
        }
    )
    if event.date:
        form["date_qualifier"] = event.date.qualifier
        for prefix, value in (
            ("date_", event.date.start),
            ("date_end_", event.date.end),
        ):
            if value:
                for part, number in value.to_data().items():
                    form[prefix + part] = str(number) if number is not None else ""
    for field in event.extra_fields:
        form.add("extra_label", field.label)
        form.add("extra_value", field.value)
    return form
