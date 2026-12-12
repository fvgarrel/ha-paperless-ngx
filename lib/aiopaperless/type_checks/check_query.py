"""Type checks of the query API, run by mypy in CI and never executed.

Lines that must not type check carry a "type: ignore" comment with the
expected error code. Since warn_unused_ignores is on, mypy fails if such a
line type checks after all.
"""

from datetime import date, datetime
from typing import assert_type

from aiopaperless import (
    Condition,
    Correspondent,
    CustomField,
    Document,
    DocumentQuery,
    NamedObjectFields,
    PaperlessClient,
    Query,
    Tag,
    TagFields,
)


async def check_documents(
    client: PaperlessClient, inbox: Tag, bank: Correspondent
) -> None:
    """The lambdas get typed fields, and queries keep their type."""
    query = (
        client.documents.where(lambda d: d.correspondent == bank)
        .where(lambda d: d.tags.contains(inbox) & d.is_in_inbox)
        .where(lambda d: d.created >= date(2026, 1, 1))
        .where(lambda d: d.added < datetime(2026, 12, 1))
        .order_by(lambda d: (d.created.desc(), d.id))
        .search("bill")
        .limit(10)
    )
    assert_type(query, DocumentQuery)
    assert_type(await query.first(), Document | None)
    assert_type(await query.to_list(), list[Document])
    assert_type(await query.count(), int)
    assert_type(await query.exists(), bool)
    async for document in query:
        assert_type(document, Document)
    async for document in client.documents:
        assert_type(document, Document)
    assert_type(client.documents.where(lambda d: ~d.is_in_inbox), DocumentQuery)


async def check_named_objects(client: PaperlessClient, field: CustomField) -> None:
    """Named objects have their own fields."""
    assert_type(client.tags.where(lambda t: t.is_root), Query[Tag, TagFields])
    assert_type(
        client.correspondents.where(lambda c: c.name.contains("bank")),
        Query[Correspondent, NamedObjectFields],
    )
    assert_type(
        await client.custom_fields.where(lambda f: f.id == field.id).first(),
        CustomField | None,
    )


def check_errors(client: PaperlessClient, tag: Tag) -> None:
    """Conditions Paperless-ngx cannot run do not type check."""
    # Texts compare with contains(), equals() and so on, not with ==.
    client.documents.where(lambda d: d.title == "Bill")  # type: ignore[arg-type,return-value,comparison-overlap]
    # A correspondent is not a tag.
    client.documents.where(lambda d: d.correspondent == tag)  # type: ignore[arg-type,return-value]
    # Paperless-ngx has no OR between filters.
    client.documents.where(lambda d: d.tags.contains(tag) | d.is_in_inbox)  # type: ignore[operator]
    # Paperless-ngx cannot sort by content.
    client.documents.order_by(lambda d: d.content.asc())  # type: ignore[attr-defined]
    # Dates are compared with dates.
    client.documents.where(lambda d: d.created >= "2026-01-01")  # type: ignore[operator]
    # Only documents have a full-text search.
    client.tags.search("bill")  # type: ignore[attr-defined]
    # Only tags have is_root.
    client.correspondents.where(lambda c: c.is_root)  # type: ignore[attr-defined]
    # Paperless-ngx cannot exclude a single ID, number or date.
    client.documents.where(lambda d: d.id != 1)  # type: ignore[arg-type,return-value]
    client.documents.where(lambda d: d.archive_serial_number != 1)  # type: ignore[arg-type,return-value]
    client.documents.where(lambda d: d.created != date(2026, 1, 1))  # type: ignore[arg-type,return-value]
    # Objects with an ID work like the ID, other values do not.
    client.documents.where(lambda d: d.id == tag)
    client.documents.where(lambda d: d.id == "1")  # type: ignore[arg-type,return-value]


def check_condition_type(condition: Condition) -> None:
    """Conditions combine with & only."""
    assert_type(condition & condition, Condition)


def check_condition_and(condition: Condition) -> None:
    """A condition has no truth value, so "and" is an error."""
    _ = condition and condition  # type: ignore[unreachable]
