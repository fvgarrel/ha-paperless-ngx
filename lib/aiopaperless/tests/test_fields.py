"""Tests for the translation of query conditions into Paperless-ngx filters."""

from collections.abc import Callable
from datetime import UTC, date, datetime

from aiopaperless import (
    Condition,
    Correspondent,
    CustomField,
    CustomFieldDataType,
    DocumentFields,
    DocumentType,
    NamedObjectFields,
    Ordering,
    Tag,
    TagFields,
)
from aiopaperless.fields import compile_conditions
import pytest

D = DocumentFields()
INBOX = Tag(id=1, name="Inbox", is_inbox_tag=True)
INVOICE = Tag(id=3, name="Invoice", is_inbox_tag=False)
BANK = Correspondent(id=5, name="Bank")
BILL = DocumentType(id=2, name="Bill")
DUE = CustomField(id=7, name="Due", data_type=CustomFieldDataType.DATE)


def _params(*conditions: Condition) -> dict[str, str | tuple[int, ...]] | None:
    """Return the query parameters of conditions."""
    return compile_conditions(conditions)


@pytest.mark.parametrize(
    ("condition", "params"),
    [
        (lambda: D.id == 4, {"id": "4"}),
        (lambda: D.id == INBOX, {"id": "1"}),
        (lambda: D.id.is_in(3, 1, 3), {"id__in": (1, 3)}),
        (lambda: D.id.is_in(INVOICE, INBOX), {"id__in": (1, 3)}),
        (lambda: D.title.contains("Bill"), {"title__icontains": "Bill"}),
        (lambda: D.title.startswith("Bill"), {"title__istartswith": "Bill"}),
        (lambda: D.title.endswith("2026"), {"title__iendswith": "2026"}),
        (lambda: D.title.equals("bill"), {"title__iexact": "bill"}),
        (lambda: D.content.contains("IBAN"), {"content__icontains": "IBAN"}),
        (
            lambda: D.original_file_name.contains(".pdf"),
            {"original_filename__icontains": ".pdf"},
        ),
        (lambda: D.mime_type.contains("pdf"), {"mime_type": "pdf"}),
        (lambda: D.correspondent == 5, {"correspondent__id": "5"}),
        (lambda: D.correspondent == BANK, {"correspondent__id": "5"}),
        (lambda: D.correspondent != BANK, {"correspondent__id__none": (5,)}),
        (lambda: D.correspondent.is_in(BANK, 6), {"correspondent__id__in": (5, 6)}),
        (lambda: D.correspondent.not_in(6, BANK), {"correspondent__id__none": (5, 6)}),
        (D.correspondent.is_null, {"correspondent__isnull": "true"}),
        (D.correspondent.is_not_null, {"correspondent__isnull": "false"}),
        (
            lambda: D.correspondent.name.contains("bank"),
            {"correspondent__name__icontains": "bank"},
        ),
        (lambda: D.document_type == BILL, {"document_type__id": "2"}),
        (
            lambda: D.document_type.name.equals("Bill"),
            {"document_type__name__iexact": "Bill"},
        ),
        (lambda: D.storage_path.not_in(4), {"storage_path__id__none": (4,)}),
        (D.storage_path.is_null, {"storage_path__isnull": "true"}),
        (lambda: D.owner == 3, {"owner__id": "3"}),
        (D.owner.is_null, {"owner__isnull": "true"}),
        (lambda: D.tags.contains(INVOICE, 1), {"tags__id__all": (1, 3)}),
        (lambda: D.tags.contains_any(INBOX, 2), {"tags__id__in": (1, 2)}),
        # Has one of one tag: has the tag.
        (lambda: D.tags.contains_any(INBOX), {"tags__id__all": (1,)}),
        (lambda: D.tags.contains_none(INBOX), {"tags__id__none": (1,)}),
        (D.tags.is_empty, {"is_tagged": "false"}),
        (D.tags.is_not_empty, {"is_tagged": "true"}),
        (lambda: D.tags.name.contains("inv"), {"tags__name__icontains": "inv"}),
        (lambda: D.custom_fields.contains(DUE), {"custom_fields__id__all": (7,)}),
        (lambda: D.custom_fields.contains_any(7, 8), {"custom_fields__id__in": (7, 8)}),
        (lambda: D.custom_fields.contains_none(DUE), {"custom_fields__id__none": (7,)}),
        (D.custom_fields.is_empty, {"has_custom_fields": "false"}),
        (D.custom_fields.is_not_empty, {"has_custom_fields": "true"}),
        (lambda: D.is_in_inbox, {"is_in_inbox": "true"}),
        (lambda: ~D.is_in_inbox, {"is_in_inbox": "false"}),
        (lambda: D.created > date(2026, 1, 1), {"created__gt": "2026-01-01"}),
        (lambda: D.created >= date(2026, 1, 1), {"created__gte": "2026-01-01"}),
        (lambda: D.created < date(2026, 1, 1), {"created__lt": "2026-01-01"}),
        (lambda: D.created <= date(2026, 1, 1), {"created__lte": "2026-01-01"}),
        (lambda: date(2026, 1, 1) <= D.created, {"created__gte": "2026-01-01"}),
        (
            lambda: D.created == date(2026, 1, 1),
            {"created__gte": "2026-01-01", "created__lte": "2026-01-01"},
        ),
        (
            lambda: D.added >= datetime(2026, 12, 1, 8, tzinfo=UTC),
            {"added__gte": "2026-12-01T08:00:00+00:00"},
        ),
        (lambda: D.added > date(2026, 12, 1), {"added__date__gt": "2026-12-01"}),
        (lambda: D.modified < date(2026, 12, 1), {"modified__date__lt": "2026-12-01"}),
        (
            lambda: D.modified <= datetime(2026, 12, 1, 8),
            {"modified__lte": "2026-12-01T08:00:00"},
        ),
        (lambda: D.archive_serial_number == 42, {"archive_serial_number": "42"}),
        (lambda: D.archive_serial_number > 42, {"archive_serial_number__gt": "42"}),
        (lambda: D.archive_serial_number >= 42, {"archive_serial_number__gte": "42"}),
        (lambda: D.archive_serial_number < 42, {"archive_serial_number__lt": "42"}),
        (lambda: D.archive_serial_number <= 42, {"archive_serial_number__lte": "42"}),
        (D.archive_serial_number.is_null, {"archive_serial_number__isnull": "true"}),
        (
            D.archive_serial_number.is_not_null,
            {"archive_serial_number__isnull": "false"},
        ),
        (lambda: TagFields().is_root, {"is_root": "true"}),
        (lambda: NamedObjectFields().name.contains("in"), {"name__icontains": "in"}),
        (lambda: NamedObjectFields().id.is_in(2, 1), {"id__in": (1, 2)}),
    ],
)
def test_condition_params(
    condition: Callable[[], Condition], params: dict[str, object]
) -> None:
    """Every field builds the query parameters Paperless-ngx expects."""
    assert _params(condition()) == params


def test_conditions_combined() -> None:
    """Conditions on different parameters are all sent."""
    assert _params(
        (D.correspondent == 5) & D.is_in_inbox, D.created >= date(2026, 1, 1)
    ) == {
        "correspondent__id": "5",
        "is_in_inbox": "true",
        "created__gte": "2026-01-01",
    }


@pytest.mark.parametrize(
    ("conditions", "params"),
    [
        # Has all of A and all of B: has all of both.
        ((D.tags.contains(1), D.tags.contains(3, 1)), {"tags__id__all": (1, 3)}),
        (
            (D.tags.contains_none(1), D.tags.contains_none(2)),
            {"tags__id__none": (1, 2)},
        ),
        # Is one of A and one of B: is one of both.
        ((D.id.is_in(1, 2), D.id.is_in(2, 3)), {"id__in": (2,)}),
        (
            (D.correspondent.is_in(1, 2), D.correspondent.is_in(3, 2)),
            {"correspondent__id__in": (2,)},
        ),
        # Has one of A and one of A: has one of A.
        (
            (D.tags.contains_any(1, 2), D.tags.contains_any(2, 1)),
            {"tags__id__in": (1, 2)},
        ),
        # Has one of one tag: has the tag, which joins the other tags.
        (
            (D.tags.contains_any(1), D.tags.contains_any(2)),
            {"tags__id__all": (1, 2)},
        ),
        (
            (D.tags.contains(1), D.tags.contains_any(2), D.tags.contains_any(3, 4)),
            {"tags__id__all": (1, 2), "tags__id__in": (3, 4)},
        ),
        (
            (D.correspondent != 1, D.correspondent != 2),
            {"correspondent__id__none": (1, 2)},
        ),
        # The same value twice is no conflict.
        ((D.is_in_inbox, D.is_in_inbox), {"is_in_inbox": "true"}),
        ((D.correspondent == 1, D.correspondent == 1), {"correspondent__id": "1"}),
        # The stricter bound of a range is kept.
        (
            (D.created >= date(2026, 1, 1), D.created >= date(2026, 2, 1)),
            {"created__gte": "2026-02-01"},
        ),
        (
            (D.created > date(2026, 2, 1), D.created > date(2026, 1, 1)),
            {"created__gt": "2026-02-01"},
        ),
        (
            (D.created <= date(2026, 3, 1), D.created <= date(2026, 2, 1)),
            {"created__lte": "2026-02-01"},
        ),
        (
            (D.created < date(2026, 2, 1), D.created < date(2026, 3, 1)),
            {"created__lt": "2026-02-01"},
        ),
        (
            (D.created == date(2026, 1, 1), D.created >= date(2025, 12, 1)),
            {"created__gte": "2026-01-01", "created__lte": "2026-01-01"},
        ),
        # A range without dates is no conflict; it matches no document.
        (
            (D.created == date(2026, 1, 1), D.created >= date(2026, 1, 2)),
            {"created__gte": "2026-01-02", "created__lte": "2026-01-01"},
        ),
        (
            (D.added >= date(2026, 1, 1), D.added >= date(2026, 2, 1)),
            {"added__date__gte": "2026-02-01"},
        ),
        (
            (D.archive_serial_number > 5, D.archive_serial_number > 10),
            {"archive_serial_number__gt": "10"},
        ),
        (
            (D.archive_serial_number <= 5, D.archive_serial_number <= 3),
            {"archive_serial_number__lte": "3"},
        ),
        # Has all or none of no objects: no restriction.
        ((D.tags.contains(),), {}),
        ((D.tags.contains_none(),), {}),
    ],
)
def test_conditions_merged(
    conditions: tuple[Condition, ...], params: dict[str, object]
) -> None:
    """Conditions on the same parameter are merged where possible."""
    assert _params(*conditions) == params


@pytest.mark.parametrize(
    "conditions",
    [
        (D.id.is_in(),),
        (D.tags.contains_any(),),
        (D.correspondent.is_in(),),
        (D.correspondent.is_in(1), D.correspondent.is_in(2)),
    ],
)
def test_conditions_match_nothing(conditions: tuple[Condition, ...]) -> None:
    """A list of allowed IDs that is empty matches no object."""
    assert _params(*conditions) is None


@pytest.mark.parametrize(
    "conditions",
    [
        (D.is_in_inbox, ~D.is_in_inbox),
        (D.correspondent == 1, D.correspondent == 2),
        (D.archive_serial_number == 1, D.archive_serial_number == 2),
        # Paperless-ngx takes one list of tags one of which a document has.
        (D.tags.contains_any(1, 2), D.tags.contains_any(2, 3)),
        # Bounds of times are not merged.
        (
            D.added >= datetime(2026, 1, 1, tzinfo=UTC),
            D.added >= datetime(2026, 2, 1, tzinfo=UTC),
        ),
    ],
)
def test_conditions_conflict(conditions: tuple[Condition, ...]) -> None:
    """Contradicting conditions raise ValueError."""
    with pytest.raises(ValueError, match="Conflicting conditions"):
        _params(*conditions)


def test_condition_has_no_truth_value() -> None:
    """Conditions cannot be combined with and or or."""
    with pytest.raises(TypeError, match="no truth value"):
        bool(D.correspondent == 5)
    with pytest.raises(TypeError, match="no truth value"):
        _ = (D.correspondent == 5) and D.is_in_inbox


def test_condition_and_other_type() -> None:
    """Only conditions can be combined with &."""
    with pytest.raises(TypeError):
        _ = D.is_in_inbox & True  # type: ignore[operator]


@pytest.mark.parametrize(
    "condition",
    [
        lambda: D.id != 1,
        lambda: D.archive_serial_number != 1,
        lambda: D.created != date(2026, 1, 1),
    ],
)
def test_unsupported_operators(condition: Callable[[], object]) -> None:
    """Operators Paperless-ngx does not support raise TypeError."""
    with pytest.raises(TypeError, match="Paperless-ngx cannot filter"):
        condition()


@pytest.mark.parametrize(
    "condition",
    [
        lambda: D.id == "4",
        lambda: D.correspondent == True,  # noqa: E712
        lambda: D.tags.contains("1"),
        lambda: D.title.contains(None),
        lambda: D.mime_type.contains(4),
        lambda: D.archive_serial_number == None,  # noqa: E711
        lambda: D.archive_serial_number > True,
        lambda: D.archive_serial_number <= 1.5,
        lambda: D.created >= datetime(2026, 1, 1, tzinfo=UTC),
        lambda: D.created == "2026-01-01",
        lambda: D.added > "2026-01-01",
    ],
)
def test_invalid_values(condition: Callable[[], object]) -> None:
    """Values of the wrong type raise TypeError."""
    with pytest.raises(TypeError, match="Expected"):
        condition()


@pytest.mark.parametrize("text", ["", "  "])
def test_empty_texts(text: str) -> None:
    """Empty texts raise ValueError, since Paperless-ngx would ignore them."""
    with pytest.raises(ValueError, match="text is empty"):
        D.title.contains(text)


def test_ordering() -> None:
    """Sortable fields build the sort keys of Paperless-ngx."""
    assert str(D.created.asc()) == "created"
    assert str(D.added.desc()) == "-added"
    assert str(D.correspondent.name.asc()) == "correspondent__name"
    assert str(D.owner.desc()) == "-owner"
    assert str(NamedObjectFields().name.asc()) == "name"
    assert D.id.desc() == Ordering("id", descending=True)


def test_repr() -> None:
    """Fields and conditions show their query parameters."""
    assert repr(D.title) == "SortableTextField('title')"
    assert repr(D.is_in_inbox) == "BoolField('is_in_inbox')"
    assert repr(D.correspondent == 5) == (
        "Condition(Filter(name='correspondent__id', value='5', merge='single'))"
    )


def test_fields_are_hashable() -> None:
    """Fields with comparison operators can still be used in sets."""
    assert len({D.id, D.created, D.correspondent, D.archive_serial_number}) == 4
