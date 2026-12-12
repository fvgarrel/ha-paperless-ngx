"""Tests for the collection endpoints of the Paperless-ngx client."""

from datetime import timedelta, timezone

from aiopaperless import (
    Correspondent,
    CustomField,
    CustomFieldDataType,
    CustomFieldInstance,
    DocumentType,
    PaperlessClient,
    PaperlessForbiddenError,
    PaperlessNotFoundError,
    PaperlessValidationError,
    Tag,
)
from conftest import MockPaperless, load_fixture
import pytest

DOCUMENT_FIELDS = (
    "id,title,tags,correspondent,document_type,created,added,"
    "archive_serial_number,original_file_name,custom_fields,user_can_change"
)
CET = timezone(timedelta(hours=1))


def _page(results: list[object], *, next_page: str | None = None) -> dict[str, object]:
    """Return a page of a list endpoint."""
    return {
        "count": len(results),
        "next": next_page,
        "previous": None,
        "results": results,
    }


async def test_documents_get(client: PaperlessClient, paperless: MockPaperless) -> None:
    """One document is requested with the fields of the model."""
    page = load_fixture("paperless_3_6_documents_page_2.json")
    paperless.reply("/api/documents/1/", page["results"][0])

    document = await client.documents.get(1)

    assert document.title == "Electricity bill December"
    [request] = paperless.requests
    assert request.query == {"fields": DOCUMENT_FIELDS}


async def test_documents_get_not_found(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """An unknown document raises PaperlessNotFoundError."""
    paperless.reply(
        "/api/documents/9/",
        {"detail": "No Document matches the given query."},
        status=404,
    )

    with pytest.raises(PaperlessNotFoundError):
        await client.documents.get(9)


async def test_documents_update_remove_inbox_tags(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Removing the inbox tags sends only that flag and lists it in fields."""
    paperless.reply(
        "/api/documents/1/",
        load_fixture("paperless_3_6_document_patch.json"),
        method="PATCH",
    )

    document = await client.documents.update(1, remove_inbox_tags=True)

    assert document.tags == [3]
    # PATCH responses carry the full permissions instead of user_can_change.
    assert document.user_can_change is None
    [request] = paperless.requests
    assert request.method == "PATCH"
    assert request.json() == {"remove_inbox_tags": True}
    # The server ignores written fields that are not listed in fields.
    assert request.query == {"fields": f"{DOCUMENT_FIELDS},remove_inbox_tags"}


async def test_documents_update_title_and_tags(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Title and tags are sent as given."""
    paperless.reply(
        "/api/documents/1/",
        load_fixture("paperless_3_6_document_patch.json"),
        method="PATCH",
    )

    await client.documents.update(1, title="Bill", tags=(3, 1))

    [request] = paperless.requests
    assert request.json() == {"title": "Bill", "tags": [3, 1]}
    # Title and tags are fields of the model already.
    assert request.query == {"fields": DOCUMENT_FIELDS}


async def test_documents_update_custom_fields(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Custom fields are sent as a list that replaces those of the document."""
    paperless.reply(
        "/api/documents/1/",
        load_fixture("paperless_3_6_document_patch.json"),
        method="PATCH",
    )

    await client.documents.update(
        1,
        custom_fields=[
            CustomFieldInstance(field=1, value="2026-12-31"),
            CustomFieldInstance(field=2, value=None),
        ],
    )

    [request] = paperless.requests
    assert request.json() == {
        "custom_fields": [
            {"field": 1, "value": "2026-12-31"},
            {"field": 2, "value": None},
        ]
    }
    assert request.query == {"fields": DOCUMENT_FIELDS}


async def test_documents_update_remove_all_custom_fields(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """An empty list of custom fields is sent, so all are removed."""
    paperless.reply(
        "/api/documents/1/",
        load_fixture("paperless_3_6_document_patch.json"),
        method="PATCH",
    )

    document = await client.documents.update(1, custom_fields=[])

    assert document.custom_fields == []
    [request] = paperless.requests
    assert request.json() == {"custom_fields": []}


async def test_documents_update_nothing(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """An update without fields is rejected before any request."""
    with pytest.raises(ValueError, match="No field"):
        await client.documents.update(1)

    assert paperless.requests == []


async def test_documents_update_rejected(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Field errors of a rejected update are available on the exception."""
    paperless.reply(
        "/api/documents/1/",
        {"title": ["Ensure this field has no more than 128 characters."]},
        method="PATCH",
        status=400,
    )

    with pytest.raises(PaperlessValidationError) as err:
        await client.documents.update(1, title="x" * 129)

    assert err.value.errors == {
        "title": ["Ensure this field has no more than 128 characters."]
    }


async def test_documents_update_forbidden(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A document the user may not change raises PaperlessForbiddenError."""
    paperless.reply(
        "/api/documents/1/",
        {"detail": "You do not have permission to perform this action."},
        method="PATCH",
        status=403,
    )

    with pytest.raises(PaperlessForbiddenError):
        await client.documents.update(1, remove_inbox_tags=True)


async def test_tags(client: PaperlessClient, paperless: MockPaperless) -> None:
    """Tags are parsed with their inbox flag from a real response."""
    paperless.reply("/api/tags/", load_fixture("paperless_3_6_tags.json"))

    assert await client.tags.to_list() == [
        Tag(id=1, name="Inbox", is_inbox_tag=True),
        Tag(id=2, name="Inbox Partner", is_inbox_tag=True),
        Tag(id=3, name="Invoice", is_inbox_tag=False),
    ]


async def test_correspondents(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Correspondents are parsed from a real response."""
    paperless.reply(
        "/api/correspondents/", load_fixture("paperless_3_6_correspondents.json")
    )

    assert await client.correspondents.to_list() == [
        Correspondent(id=1, name="Stadtwerke")
    ]


async def test_document_types(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Document types are parsed from a real response."""
    paperless.reply(
        "/api/document_types/", load_fixture("paperless_3_6_document_types.json")
    )

    assert await client.document_types.to_list() == [DocumentType(id=1, name="Bill")]


async def test_custom_fields(client: PaperlessClient, paperless: MockPaperless) -> None:
    """Custom fields are parsed with their data type from a real response."""
    paperless.reply(
        "/api/custom_fields/", load_fixture("paperless_3_6_custom_fields.json")
    )

    assert await client.custom_fields.to_list() == [
        CustomField(id=2, name="Amount", data_type=CustomFieldDataType.MONETARY),
        CustomField(id=1, name="Due date", data_type=CustomFieldDataType.DATE),
        CustomField(id=3, name="Paid on", data_type=CustomFieldDataType.DATE),
    ]


async def test_custom_fields_unknown_data_type(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A data type of a newer server does not break parsing."""
    paperless.reply(
        "/api/custom_fields/",
        _page([{"id": 4, "name": "Location", "data_type": "geo"}]),
    )

    [field] = await client.custom_fields.to_list()

    assert field.data_type is CustomFieldDataType.UNKNOWN


async def test_custom_fields_forbidden(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Listing custom fields without the permission to view them is refused."""
    paperless.reply(
        "/api/custom_fields/",
        {"detail": "You do not have permission to perform this action."},
        status=403,
    )

    with pytest.raises(PaperlessForbiddenError):
        await client.custom_fields.to_list()
