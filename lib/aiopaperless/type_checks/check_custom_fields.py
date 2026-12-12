"""Type checks of conditions on custom field values, run by mypy in CI.

Lines that must not type check carry a "type: ignore" comment with the
expected error code. Since warn_unused_ignores is on, mypy fails if such a
line type checks after all.
"""

from datetime import date
from typing import assert_type

from aiopaperless import (
    Condition,
    CustomField,
    CustomFieldCondition,
    CustomFieldValue,
    Document,
    DocumentFields,
    Ordering,
    PaperlessClient,
    Tag,
)


async def check_custom_field_conditions(
    client: PaperlessClient, due: CustomField, related: Document
) -> None:
    """Conditions on custom field values join with &, | and ~."""
    d = DocumentFields()
    value = d.custom_field(due)
    assert_type(value, CustomFieldValue)
    assert_type(DocumentFields.custom_field(7), CustomFieldValue)
    overdue = value < date(2026, 12, 12)
    assert_type(overdue, CustomFieldCondition)
    assert_type(overdue | ~value.exists(), CustomFieldCondition)
    assert_type(overdue & value.is_not_null(), CustomFieldCondition)
    assert_type(overdue & d.is_in_inbox, Condition)
    assert_type(d.is_in_inbox & overdue, Condition)
    assert_type(value != "today", CustomFieldCondition)
    assert_type(d.custom_field(8).is_in("open", 2, 1.5), CustomFieldCondition)
    assert_type(d.custom_field(8).contains("urgent"), CustomFieldCondition)
    assert_type(d.custom_field(9).links_to(related, 3), CustomFieldCondition)
    assert_type(value.asc(), Ordering)
    documents = client.documents.where(
        lambda d: (d.custom_field(due) < "today") | ~d.custom_field(due).exists()
    ).order_by(lambda d: d.custom_field(due).desc())
    assert_type(await documents.to_list(), list[Document])


def check_custom_field_errors(
    client: PaperlessClient, due: CustomField, tag: Tag
) -> None:
    """| and ~ of other conditions and wrong values do not type check."""
    d = DocumentFields()
    overdue = d.custom_field(due) < date(2026, 12, 12)
    _ = overdue | d.is_in_inbox  # type: ignore[operator]
    _ = (d.correspondent == 1) | overdue  # type: ignore[operator]
    _ = ~(d.correspondent == 1)  # type: ignore[operator]
    _ = ~(overdue & d.is_in_inbox)  # type: ignore[operator]
    _ = (overdue & d.is_in_inbox) | overdue  # type: ignore[operator]
    _ = d.custom_field(due).links_to(tag)  # type: ignore[arg-type]
    client.documents.where(lambda d: d.custom_field(due) == None)  # type: ignore[arg-type,return-value]  # noqa: E711
    _ = d.custom_field(due) < [1]  # type: ignore[operator]
    _ = d.custom_field(due).contains(1)  # type: ignore[arg-type]
    _ = d.custom_field("Due")  # type: ignore[arg-type]
    _ = d.custom_field(due).links_to("1")  # type: ignore[arg-type]
