"""Type checks of bulk edits and deletes of queries, run by mypy in CI.

Lines that must not type check carry a "type: ignore" comment with the
expected error code. Since warn_unused_ignores is on, mypy fails if such a
line type checks after all.
"""

from datetime import date
from typing import assert_type

from aiopaperless import (
    BulkResult,
    Correspondent,
    CustomField,
    DocumentType,
    PaperlessClient,
    Tag,
)


async def check_bulk(
    client: PaperlessClient,
    inbox: Tag,
    done: Tag,
    bank: Correspondent,
    bill: DocumentType,
    due: CustomField,
) -> None:
    """Queries of documents can change and delete all matches."""
    query = client.documents.where(lambda d: d.tags.contains(inbox))
    result = await query.update(
        correspondent=bank,
        document_type=bill.id,
        storage_path=None,
        add_tags=[done],
        remove_tags=(inbox.id,),
        set_custom_fields={due: date(2026, 12, 31), 8: "text", 9: [1, 2], 10: None},
        remove_custom_fields=[11],
    )
    assert_type(result, BulkResult)
    assert_type(result.document_ids, tuple[int, ...])
    assert_type(result.task_ids, tuple[str, ...])
    await query.update(correspondent=None, wait=False)
    assert_type(await query.delete(), BulkResult)
    await client.documents.query().delete(wait=False, all_documents=True)
    await client.documents.search("bill").limit(5).update(add_tags=[done])
    assert_type(await client.wait_for_task(result.task_ids[0]), None)


async def check_custom_field_values(
    client: PaperlessClient, due: CustomField, by_field: dict[CustomField, date]
) -> None:
    """Custom field values can come from dicts keyed by IDs or by fields."""
    query = client.documents.where(lambda d: d.is_in_inbox)
    by_id: dict[int, str] = {due.id: "2026-12-31"}
    await query.update(set_custom_fields=by_id)
    await query.update(set_custom_fields=by_field)
    await query.update(set_custom_fields={due: None, 8: [1]})
    await query.update(remove_custom_fields=[due, 8])


async def check_bulk_errors(
    client: PaperlessClient, inbox: Tag, bank: Correspondent
) -> None:
    """Wrong values and bulk edits of other collections do not type check."""
    query = client.documents.where(lambda d: d.is_in_inbox)
    await query.update(correspondent="bank")  # type: ignore[arg-type]
    await query.update(correspondent=inbox)  # type: ignore[arg-type]
    await query.update(document_type=inbox)  # type: ignore[arg-type]
    await query.update(storage_path=inbox)  # type: ignore[arg-type]
    await query.update(add_tags=[bank])  # type: ignore[list-item]
    await query.update(remove_custom_fields=[inbox])  # type: ignore[list-item]
    await query.update(add_tags=inbox)  # type: ignore[arg-type]
    await query.update(set_custom_fields={"due": 1})  # type: ignore[dict-item]
    await query.update(set_custom_fields={1: {1, 2}})  # type: ignore[dict-item]
    await query.update(1)  # type: ignore[call-arg]
    await query.delete(True)  # type: ignore[call-arg]
    await client.tags.where(lambda t: t.is_root).delete()  # type: ignore[attr-defined]
