"""Tests for changing documents and saving them with save()."""

import asyncio
import copy
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
import math
from typing import Any, ClassVar

from aiopaperless import (
    CustomField,
    CustomFieldDataType,
    CustomFieldInstance,
    Document,
    FieldChange,
    PaperlessClient,
    PaperlessForbiddenError,
    PaperlessNotFoundError,
    PaperlessValidationError,
    TrackedEntity,
)
from aiopaperless.models import parse_model
from conftest import MockPaperless, load_fixture
import pytest

DOCUMENT_FIELDS = (
    "id,title,tags,correspondent,document_type,created,added,"
    "archive_serial_number,original_file_name,custom_fields,user_can_change"
)
DUE = CustomField(id=7, name="Due", data_type=CustomFieldDataType.DATE)


def _document_data(**changes: Any) -> dict[str, Any]:
    """Return a document as the server sends it."""
    page = load_fixture("paperless_3_6_documents_page_2.json")
    return {**page["results"][0], **changes}


def _patch_response(**changes: Any) -> dict[str, Any]:
    """Return the response to a change, which has no user_can_change."""
    return {**load_fixture("paperless_3_6_document_patch.json"), **changes}


async def _loaded(client: PaperlessClient, paperless: MockPaperless) -> Document:
    """Return document 1 loaded through the client, and forget the request."""
    paperless.reply("/api/documents/1/", _document_data())
    document = await client.documents.get(1)
    paperless.requests.clear()
    return document


def test_changes_are_tracked() -> None:
    """Changes to fields and inside lists are tracked until discarded."""
    document = Document.from_dict(_document_data())
    assert not document.is_changed
    assert document.changes == {}

    document.title = "Bill"
    document.tags.append(5)
    document.created = date(2026, 11, 30)

    assert document.is_changed
    assert document.changes == {
        "title": FieldChange(old="Electricity bill December", new="Bill"),
        "tags": FieldChange(old=[1, 2, 3], new=[1, 2, 3, 5]),
        "created": FieldChange(old=date(2026, 12, 1), new=date(2026, 11, 30)),
    }
    # The old values are copies, so changing them changes nothing.
    document.changes["tags"].old.append(9)
    assert document.changes["tags"].old == [1, 2, 3]

    document.discard_changes()

    assert not document.is_changed
    assert document.title == "Electricity bill December"
    assert document.tags == [1, 2, 3]
    # The values put back are copies of the remembered ones.
    document.tags.append(6)
    assert document.changes["tags"] == FieldChange(old=[1, 2, 3], new=[1, 2, 3, 6])


def test_change_back_is_no_change() -> None:
    """A field set back to its loaded value counts as unchanged."""
    document = Document.from_dict(_document_data())

    document.tags.append(5)
    document.tags.remove(5)
    document.title = "Electricity bill December"

    assert not document.is_changed


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("id", 2),
        ("added", None),
        ("original_file_name", "other.pdf"),
        ("user_can_change", False),
    ],
)
def test_read_only_fields(name: str, value: object) -> None:
    """Fields the server does not let clients change cannot be assigned."""
    document = Document.from_dict(_document_data())

    with pytest.raises(AttributeError, match=f"Document.{name} cannot be changed"):
        setattr(document, name, value)


def test_document_not_hashable() -> None:
    """Documents can change, so they are not hashable."""
    with pytest.raises(TypeError):
        hash(Document.from_dict(_document_data()))


def test_equality_ignores_tracking() -> None:
    """Documents with the same values are equal, loaded or not."""
    document = Document.from_dict(_document_data())
    other = Document.from_dict(_document_data())
    other.title = "Bill"
    other.discard_changes()

    assert document == other
    assert "snapshot" not in repr(document)
    assert "_snapshot" not in document.to_dict()


async def test_save_sends_changed_fields(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Only changed fields are sent; the response is taken over."""
    document = await _loaded(client, paperless)
    paperless.reply(
        "/api/documents/1/", _patch_response(title="Bill", tags=[3]), method="PATCH"
    )
    document.title = "Bill"
    document.tags.remove(1)
    document.tags.remove(2)
    document.created = date(2026, 11, 30)

    await document.save()

    [request] = paperless.requests
    assert request.method == "PATCH"
    assert request.json() == {"title": "Bill", "tags": [3], "created": "2026-11-30"}
    assert request.query == {"fields": DOCUMENT_FIELDS}
    # The server's values count as unchanged, here its created date.
    assert document.created == date(2026, 12, 1)
    assert not document.is_changed
    # Responses to changes leave out user_can_change, so it is kept.
    assert document.user_can_change is True


async def test_save_takes_over_read_only_fields(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Values the server changed, also read-only ones, are taken over."""
    document = await _loaded(client, paperless)
    paperless.reply(
        "/api/documents/1/",
        _patch_response(title="Bill", original_file_name="renamed.txt"),
        method="PATCH",
    )
    document.title = "Bill"

    await document.save()

    assert document.original_file_name == "renamed.txt"


async def test_change_during_save_is_kept(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A field changed while save() waits for the server stays changed."""
    document = await _loaded(client, paperless)
    paperless.reply(
        "/api/documents/1/", _patch_response(title="Bill"), method="PATCH", delay=0.05
    )
    document.title = "Bill"

    saving = asyncio.create_task(document.save())
    await asyncio.sleep(0.01)
    assert paperless.requests
    document.tags.append(9)
    document.title = "Other"
    await saving

    assert document.tags == [1, 2, 3, 9]
    assert document.title == "Other"
    # Compared with the values the server returned.
    assert document.changes == {
        "tags": FieldChange(old=[3], new=[1, 2, 3, 9]),
        "title": FieldChange(old="Bill", new="Other"),
    }


async def test_save_without_changes(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Saving an unchanged document sends nothing."""
    document = await _loaded(client, paperless)

    await document.save()

    assert paperless.requests == []


async def test_save_remove_inbox_tags(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Removing the inbox tags sends the flag and lists it in fields."""
    document = await _loaded(client, paperless)
    paperless.reply("/api/documents/1/", _patch_response(), method="PATCH")

    await document.save(remove_inbox_tags=True)

    [request] = paperless.requests
    assert request.json() == {"remove_inbox_tags": True}
    # The server ignores written fields that are not listed in fields.
    assert request.query == {"fields": f"{DOCUMENT_FIELDS},remove_inbox_tags"}
    assert document.tags == [3]
    assert not document.is_changed


async def test_save_remove_inbox_tags_with_changes(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """The flag is sent together with the changed fields."""
    document = await _loaded(client, paperless)
    paperless.reply("/api/documents/1/", _patch_response(tags=[3, 4]), method="PATCH")
    document.tags.append(4)

    await document.save(remove_inbox_tags=True)

    [request] = paperless.requests
    assert request.json() == {"tags": [1, 2, 3, 4], "remove_inbox_tags": True}
    assert request.query == {"fields": f"{DOCUMENT_FIELDS},remove_inbox_tags"}
    assert document.tags == [3, 4]


async def test_save_custom_fields(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Custom fields are sent as the whole list, as the server replaces it."""
    paperless.reply(
        "/api/documents/1/",
        _document_data(custom_fields=[{"field": 2, "value": "EUR9.90"}]),
    )
    document = await client.documents.get(1)
    response = _patch_response(
        custom_fields=[
            {"field": 7, "value": "2026-12-31"},
            {"field": 8, "value": None},
        ]
    )
    paperless.reply("/api/documents/1/", response, method="PATCH")

    document.set_custom_field(DUE, "2026-12-31")
    document.set_custom_field(8, None)
    document.remove_custom_field(2)
    await document.save()

    assert paperless.requests[1].json() == {
        "custom_fields": [
            {"field": 7, "value": "2026-12-31"},
            {"field": 8, "value": None},
        ]
    }
    assert document.custom_fields == [
        CustomFieldInstance(field=7, value="2026-12-31"),
        CustomFieldInstance(field=8, value=None),
    ]


@pytest.mark.parametrize(
    ("status", "payload", "error"),
    [
        (
            400,
            {"title": ["Ensure this field has no more than 128 characters."]},
            PaperlessValidationError,
        ),
        (
            403,
            {"detail": "You do not have permission to perform this action."},
            PaperlessForbiddenError,
        ),
        (
            404,
            {"detail": "No Document matches the given query."},
            PaperlessNotFoundError,
        ),
    ],
)
async def test_save_rejected(
    client: PaperlessClient,
    paperless: MockPaperless,
    status: int,
    payload: object,
    error: type[Exception],
) -> None:
    """A rejected change raises and keeps the local changes."""
    document = await _loaded(client, paperless)
    paperless.reply("/api/documents/1/", payload, method="PATCH", status=status)
    document.title = "x" * 129

    with pytest.raises(error):
        await document.save()

    assert document.changes["title"].new == "x" * 129


async def test_save_rejected_errors(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Field errors of a rejected change are available on the exception."""
    document = await _loaded(client, paperless)
    paperless.reply(
        "/api/documents/1/",
        {"title": ["Ensure this field has no more than 128 characters."]},
        method="PATCH",
        status=400,
    )
    document.title = "x" * 129

    with pytest.raises(PaperlessValidationError) as err:
        await document.save()

    assert err.value.errors == {
        "title": ["Ensure this field has no more than 128 characters."]
    }


async def test_refresh(client: PaperlessClient, paperless: MockPaperless) -> None:
    """Refreshing loads the document again and discards local changes."""
    document = await _loaded(client, paperless)
    paperless.reply("/api/documents/1/", _document_data(title="Renamed", tags=[3]))
    document.title = "Bill"

    await document.refresh()

    [request] = paperless.requests
    assert request.method == "GET"
    assert request.query == {"fields": DOCUMENT_FIELDS}
    assert document.title == "Renamed"
    assert document.tags == [3]
    assert not document.is_changed


async def test_refresh_failed(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A failed refresh keeps the local changes."""
    document = await _loaded(client, paperless)
    paperless.reply(
        "/api/documents/1/",
        {"detail": "No Document matches the given query."},
        status=404,
    )
    document.title = "Bill"

    with pytest.raises(PaperlessNotFoundError):
        await document.refresh()

    assert document.changes["title"].new == "Bill"


async def test_delete(client: PaperlessClient, paperless: MockPaperless) -> None:
    """Deleting sends DELETE; the server moves the document to the trash."""
    document = await _loaded(client, paperless)
    paperless.reply("/api/documents/1/", method="DELETE", status=204)

    await document.delete()

    [request] = paperless.requests
    assert request.method == "DELETE"
    assert request.path == "/api/documents/1/"


async def test_documents_of_queries_can_be_saved(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Documents from queries are loaded through the client."""
    paperless.reply(
        "/api/documents/", load_fixture("paperless_3_6_documents_page_2.json")
    )
    paperless.reply("/api/documents/1/", _patch_response(), method="PATCH")
    document = await client.documents.where(lambda d: d.is_in_inbox).first()
    assert document is not None

    document.title = "Bill"
    await document.save()

    assert paperless.requests[-1].method == "PATCH"


async def test_documents_fetched_by_id_can_be_saved(
    client: PaperlessClient, paperless: MockPaperless, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Documents fetched by ID after the first page are loaded through the client."""
    monkeypatch.setattr("aiopaperless.query.DEFAULT_PAGE_SIZE", 1)
    first = _document_data(id=2)
    paperless.reply(
        "/api/documents/",
        {"count": 2, "next": "https://x/?page=2", "previous": None, "results": [first]},
    )
    paperless.then(
        "/api/documents/",
        {"count": 2, "next": None, "previous": None, "results": [{"id": 2}, {"id": 1}]},
    )
    paperless.then(
        "/api/documents/",
        {"count": 1, "next": None, "previous": None, "results": [_document_data()]},
    )
    paperless.reply("/api/documents/1/", _patch_response(), method="PATCH")

    documents = await client.documents.to_list()
    assert paperless.requests[2].query["id__in"] == "1"
    documents[1].title = "Bill"
    await documents[1].save()

    assert paperless.requests[3].method == "PATCH"


async def test_copy_can_be_saved(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A deep copy tracks its own changes and shares the connection."""
    document = await _loaded(client, paperless)
    paperless.reply("/api/documents/1/", _patch_response(), method="PATCH")

    copied = copy.deepcopy(document)
    copied.tags.append(5)
    await copied.save()

    assert not document.is_changed
    assert document.tags == [1, 2, 3]
    assert paperless.requests[0].json() == {"tags": [1, 2, 3, 5]}


def test_replace_copies_lists() -> None:
    """dataclasses.replace() returns a document with its own lists."""
    document = Document.from_dict(
        _document_data(custom_fields=[{"field": 9, "value": [4, 5]}])
    )

    other = replace(document, title="Bill")
    other.tags.append(99)
    other.custom_fields[0].value.append(6)

    assert document.tags == [1, 2, 3]
    assert document.custom_fields == [CustomFieldInstance(field=9, value=[4, 5])]
    assert not document.is_changed


def test_change_inside_custom_field_value() -> None:
    """Changes inside the value of a custom field, such as document links, count."""
    document = Document.from_dict(
        _document_data(custom_fields=[{"field": 9, "value": [4, 5]}])
    )

    document.custom_fields[0].value.append(6)

    assert document.changes["custom_fields"] == FieldChange(
        old=[CustomFieldInstance(field=9, value=[4, 5])],
        new=[CustomFieldInstance(field=9, value=[4, 5, 6])],
    )


async def test_unbound_document(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Documents not loaded through a client cannot be saved."""
    loaded = await _loaded(client, paperless)
    for document in (
        Document.from_dict(_document_data()),
        replace(loaded, title="Bill"),
    ):
        # Nothing to send, so nothing to fail.
        await document.save()
        document.title = "Other"
        with pytest.raises(RuntimeError, match="not loaded through a PaperlessClient"):
            await document.save()
        with pytest.raises(RuntimeError, match="not loaded through a PaperlessClient"):
            await document.refresh()
        with pytest.raises(RuntimeError, match="not loaded through a PaperlessClient"):
            await document.delete()
    assert paperless.requests == []


def test_custom_field_value() -> None:
    """Values of custom fields are found by the field or its ID."""
    document = Document.from_dict(
        _document_data(
            custom_fields=[
                {"field": 7, "value": "2026-12-31"},
                {"field": 8, "value": None},
            ]
        )
    )

    assert document.custom_field_value(DUE) == "2026-12-31"
    assert document.custom_field_value(7) == "2026-12-31"
    # On the document without a value.
    assert document.custom_field_value(8, "missing") is None
    assert document.custom_field_value(9) is None
    assert document.custom_field_value(9, "missing") == "missing"


def test_set_custom_field() -> None:
    """Setting a value replaces it in place or adds the field at the end."""
    document = Document.from_dict(
        _document_data(
            custom_fields=[
                {"field": 7, "value": "2026-12-31"},
                {"field": 8, "value": None},
            ]
        )
    )

    document.set_custom_field(DUE, "2027-01-15")
    document.set_custom_field(9, 3)

    assert document.custom_fields == [
        CustomFieldInstance(field=7, value="2027-01-15"),
        CustomFieldInstance(field=8, value=None),
        CustomFieldInstance(field=9, value=3),
    ]
    assert set(document.changes) == {"custom_fields"}


def test_remove_custom_field() -> None:
    """Removing a field that is not on the document changes nothing."""
    document = Document.from_dict(
        _document_data(custom_fields=[{"field": 7, "value": "2026-12-31"}])
    )

    document.remove_custom_field(8)
    assert not document.is_changed

    document.remove_custom_field(DUE)
    assert document.custom_fields == []
    assert document.is_changed


@pytest.mark.parametrize("field", ["7", True, None, 7.0])
def test_custom_field_invalid(field: Any) -> None:
    """Custom fields are given as the field or its ID."""
    document = Document.from_dict(_document_data())

    with pytest.raises(TypeError, match="Expected an ID"):
        document.custom_field_value(field)
    with pytest.raises(TypeError, match="Expected an ID"):
        document.set_custom_field(field, 1)
    with pytest.raises(TypeError, match="Expected an ID"):
        document.remove_custom_field(field)


def test_custom_field_date_value() -> None:
    """A date becomes an ISO date text."""
    document = Document.from_dict(_document_data())

    document.set_custom_field(DUE, date(2026, 12, 31))

    assert document.custom_field_value(DUE) == "2026-12-31"


@pytest.mark.parametrize(
    "value", [datetime(2026, 12, 31, tzinfo=UTC), object(), {1, 2}, math.nan]
)
def test_custom_field_value_not_json(value: Any) -> None:
    """Values that are not JSON raise TypeError when they are set."""
    document = Document.from_dict(_document_data())

    with pytest.raises(TypeError, match="Expected a JSON value or a date"):
        document.set_custom_field(DUE, value)

    assert not document.is_changed


@dataclass(kw_only=True)
class _Label(TrackedEntity):
    """A changeable object of an endpoint without the "fields" parameter."""

    _path: ClassVar[str] = "labels/"

    id: int
    name: str


async def test_tracked_entity_without_fields_parameter(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Other tracked objects are saved and refreshed without "fields"."""
    transport = client._transport  # noqa: SLF001
    label = parse_model(_Label, {"id": 1, "name": "A"}, transport=transport)
    paperless.reply("/api/labels/1/", {"id": 1, "name": "B"}, method="PATCH")
    paperless.reply("/api/labels/1/", {"id": 1, "name": "C"})

    label.name = "B"
    await label.save()
    await label.refresh()

    assert [(request.method, request.query) for request in paperless.requests] == [
        ("PATCH", {}),
        ("GET", {}),
    ]
    assert paperless.requests[0].json() == {"name": "B"}
    assert label.name == "C"
    with pytest.raises(AttributeError, match="_Label.id cannot be changed"):
        label.id = 2
