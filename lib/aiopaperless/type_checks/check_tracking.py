"""Type checks of changing and saving documents, run by mypy in CI.

Lines that must not type check carry a "type: ignore" comment with the
expected error code. Since warn_unused_ignores is on, mypy fails if such a
line type checks after all.
"""

from datetime import date
from typing import Any, assert_type

from aiopaperless import (
    CustomField,
    CustomFieldInstance,
    Document,
    FieldChange,
    PaperlessClient,
    Tag,
)


async def check_documents(client: PaperlessClient, due: CustomField) -> None:
    """Documents from queries and get() can be changed and saved."""
    document = await client.documents.get(1)
    assert_type(document, Document)
    document.title = "Bill"
    document.tags.append(3)
    document.created = date(2026, 12, 1)
    document.correspondent = None
    document.custom_fields = [CustomFieldInstance(field=due.id, value=None)]
    document.set_custom_field(due, "2026-12-31")
    document.set_custom_field(due, date(2026, 12, 31))
    document.set_custom_field(due.id, None)
    document.set_custom_field(due.id, [1, 2])
    document.remove_custom_field(due)
    assert_type(document.custom_field_value(due), Any)
    assert_type(document.changes, dict[str, FieldChange])
    assert_type(document.is_changed, bool)
    document.discard_changes()
    assert_type(await document.save(), None)
    await document.save(remove_inbox_tags=True)
    await document.refresh()
    await document.delete()
    async for found in client.documents.where(lambda d: d.is_in_inbox):
        await found.save()


async def check_errors(document: Document, tag: Tag) -> None:
    """Wrong values and objects that cannot change do not type check."""
    document.title = None  # type: ignore[assignment]
    document.tags = [tag]  # type: ignore[list-item]
    document.created = "2026-12-01"  # type: ignore[assignment]
    document.set_custom_field("due", 1)  # type: ignore[arg-type]
    document.set_custom_field(1, object())  # type: ignore[arg-type]
    # Fields the server does not let clients change.
    document.id = 2  # type: ignore[misc]
    document.added = document.added  # type: ignore[misc]
    document.original_file_name = None  # type: ignore[misc]
    document.user_can_change = True  # type: ignore[misc]
    await document.save(True)  # type: ignore[call-arg]
    # Tags, correspondents, document types and custom fields stay frozen.
    tag.name = "Invoice"  # type: ignore[misc]
    await tag.save()  # type: ignore[attr-defined]
