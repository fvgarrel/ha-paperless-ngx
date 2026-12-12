"""Tests for conditions on and sorting by the values of custom fields."""

from collections.abc import Callable
from datetime import date, datetime
import json
import math
from typing import Any

from aiopaperless import (
    Condition,
    CustomField,
    CustomFieldCondition,
    CustomFieldDataType,
    CustomFieldValue,
    DocumentFields,
    Ordering,
    PaperlessClient,
)
from aiopaperless.fields import _CUSTOM_FIELD_OPERATORS, compile_conditions
from conftest import MockPaperless
import pytest

D = DocumentFields()
DUE = CustomField(id=7, name="Due", data_type=CustomFieldDataType.DATE)
NOTE = CustomField(id=8, name="Note", data_type=CustomFieldDataType.STRING)
PAID = CustomField(id=9, name="Paid", data_type=CustomFieldDataType.BOOLEAN)
STATUS = CustomField(id=10, name="Status", data_type=CustomFieldDataType.SELECT)
AMOUNT = CustomField(id=11, name="Amount", data_type=CustomFieldDataType.MONETARY)
LINKS = CustomField(id=12, name="Related", data_type=CustomFieldDataType.DOCUMENT_LINK)
COUNT = CustomField(id=13, name="Count", data_type=CustomFieldDataType.INTEGER)
FUTURE = CustomField(id=14, name="Future", data_type=CustomFieldDataType.UNKNOWN)


def _query(*conditions: Condition) -> Any:
    """Return the decoded custom field query of conditions."""
    params = compile_conditions(conditions)
    assert params is not None
    return json.loads(str(params["custom_field_query"]))


@pytest.mark.parametrize(
    ("condition", "query"),
    [
        (lambda: D.custom_field(DUE) == date(2026, 12, 31), [7, "exact", "2026-12-31"]),
        (lambda: D.custom_field(7) == "today", [7, "exact", "today"]),
        (lambda: D.custom_field(PAID) == True, [9, "exact", True]),  # noqa: E712
        (lambda: D.custom_field(COUNT) == 3, [13, "exact", 3]),
        (lambda: D.custom_field(AMOUNT) == 12.5, [11, "exact", 12.5]),
        (lambda: D.custom_field(DUE) > date(2026, 1, 1), [7, "gt", "2026-01-01"]),
        (lambda: D.custom_field(DUE) >= date(2026, 1, 1), [7, "gte", "2026-01-01"]),
        (lambda: D.custom_field(COUNT) < 10, [13, "lt", 10]),
        (lambda: D.custom_field(AMOUNT) <= "EUR100", [11, "lte", "EUR100"]),
        (
            lambda: D.custom_field(STATUS).is_in("open", "waiting"),
            [10, "in", ["open", "waiting"]],
        ),
        (lambda: D.custom_field(NOTE).contains("urgent"), [8, "icontains", "urgent"]),
        (lambda: D.custom_field(NOTE).startswith("To"), [8, "istartswith", "To"]),
        (lambda: D.custom_field(NOTE).endswith("!"), [8, "iendswith", "!"]),
        (lambda: D.custom_field(AMOUNT).contains("EUR"), [11, "icontains", "EUR"]),
        (
            lambda: D.custom_field(LINKS).links_to(5, 8, 5),
            [12, "contains", [5, 8]],
        ),
        (lambda: D.custom_field(NOTE).is_null(), [8, "isnull", True]),
        (lambda: D.custom_field(NOTE).is_not_null(), [8, "isnull", False]),
        (lambda: D.custom_field(NOTE).exists(), [8, "exists", True]),
        (lambda: D.custom_field(FUTURE) < 1, [14, "lt", 1]),
        (lambda: DocumentFields.custom_field(DUE).exists(), [7, "exists", True]),
    ],
)
def test_condition_query(condition: Callable[[], Condition], query: Any) -> None:
    """Every operator becomes the matching custom field query."""
    result = condition()

    assert isinstance(result, CustomFieldCondition)
    assert _query(result) == query


def test_condition_query_is_compact() -> None:
    """The query is sent as compact JSON."""
    params = compile_conditions([D.custom_field(DUE) == date(2026, 12, 31)])

    assert params == {"custom_field_query": '[7,"exact","2026-12-31"]'}


def test_or_and_not() -> None:
    """| joins with OR, & with AND and ~ negates; chains are not nested."""
    due = D.custom_field(DUE)
    paid = D.custom_field(PAID) == True  # noqa: E712
    overdue = due < date(2026, 12, 12)

    assert _query(overdue | ~due.exists()) == [
        "OR",
        [[7, "lt", "2026-12-12"], ["NOT", [7, "exists", True]]],
    ]
    assert _query(overdue | paid | due.is_null()) == [
        "OR",
        [[7, "lt", "2026-12-12"], [9, "exact", True], [7, "isnull", True]],
    ]
    assert _query(overdue & paid & due.exists()) == [
        "AND",
        [[7, "lt", "2026-12-12"], [9, "exact", True], [7, "exists", True]],
    ]
    assert _query((overdue & paid) | ~(due.exists() | paid)) == [
        "OR",
        [
            ["AND", [[7, "lt", "2026-12-12"], [9, "exact", True]]],
            ["NOT", ["OR", [[7, "exists", True], [9, "exact", True]]]],
        ],
    ]
    assert _query(~~overdue) == [7, "lt", "2026-12-12"]
    assert _query(D.custom_field(NOTE) != "x") == ["NOT", [8, "exact", "x"]]


def test_duplicates_left_out() -> None:
    """A condition that is already part of a join is not repeated."""
    due = D.custom_field(DUE)
    paid = D.custom_field(PAID) == True  # noqa: E712
    overdue = due < date(2026, 12, 12)

    assert _query(overdue & overdue) == [7, "lt", "2026-12-12"]
    assert _query(overdue | overdue) == [7, "lt", "2026-12-12"]
    assert _query(overdue, overdue) == [7, "lt", "2026-12-12"]
    assert _query((overdue | paid) | overdue) == [
        "OR",
        [[7, "lt", "2026-12-12"], [9, "exact", True]],
    ]
    assert _query(overdue & paid, paid) == [
        "AND",
        [[7, "lt", "2026-12-12"], [9, "exact", True]],
    ]


def test_every_data_type_has_operators() -> None:
    """The operators of every known data type are listed."""
    assert set(_CUSTOM_FIELD_OPERATORS) == set(CustomFieldDataType) - {
        CustomFieldDataType.UNKNOWN
    }


def test_value_has_no_truth_value(client: PaperlessClient) -> None:
    """The value of a custom field is not a condition, not even in 'and'."""
    with pytest.raises(TypeError, match="no truth value"):
        bool(D.custom_field(DUE))
    with pytest.raises(TypeError, match="no truth value"):
        client.documents.where(lambda d: d.custom_field(PAID) and d.is_in_inbox)


def test_and_with_other_conditions() -> None:
    """& with another condition gives a Condition with both filters."""
    overdue = D.custom_field(DUE) < date(2026, 12, 12)

    left = overdue & D.is_in_inbox
    right = D.is_in_inbox & overdue

    for condition in (left, right):
        assert not isinstance(condition, CustomFieldCondition)
        assert compile_conditions([condition]) == {
            "custom_field_query": '[7,"lt","2026-12-12"]',
            "is_in_inbox": "true",
        }


def test_queries_of_several_conditions_joined() -> None:
    """Custom field queries of several conditions are joined with AND."""
    due = D.custom_field(DUE)
    paid = D.custom_field(PAID) == False  # noqa: E712

    assert _query(
        (due < date(2026, 12, 12)) & D.is_in_inbox,
        paid | due.is_null(),
        due.exists() & paid,
    ) == [
        "AND",
        [
            [7, "lt", "2026-12-12"],
            ["OR", [[9, "exact", False], [7, "isnull", True]]],
            [7, "exists", True],
            [9, "exact", False],
        ],
    ]


@pytest.mark.parametrize(
    "combine",
    [
        lambda custom, other: custom | other,
        lambda custom, other: other | custom,
        lambda custom, other: ~other,
    ],
)
def test_or_and_not_only_for_custom_fields(
    combine: Callable[[Any, Any], object],
) -> None:
    """Other conditions cannot be joined with | or negated with ~."""
    custom = D.custom_field(DUE).exists()
    other = D.correspondent == 1

    with pytest.raises(TypeError):
        combine(custom, other)


@pytest.mark.parametrize(
    "condition",
    [
        lambda: D.custom_field(DUE).contains("2026"),
        lambda: D.custom_field(DUE).links_to(1),
        lambda: D.custom_field(PAID) < 1,
        lambda: D.custom_field(STATUS).startswith("o"),
        lambda: D.custom_field(STATUS) > "a",
        lambda: D.custom_field(NOTE) >= "a",
        lambda: D.custom_field(NOTE).links_to(1),
        lambda: D.custom_field(LINKS).contains("x"),
        lambda: D.custom_field(LINKS) <= 1,
        lambda: D.custom_field(LINKS) == 1,
        lambda: D.custom_field(LINKS) != 1,
        lambda: D.custom_field(LINKS).is_in(1),
        lambda: D.custom_field(COUNT).endswith("1"),
    ],
)
def test_unsupported_operators(condition: Callable[[], object]) -> None:
    """Operators the server does not support for the data type raise TypeError."""
    with pytest.raises(TypeError, match="cannot filter custom fields of type"):
        condition()


@pytest.mark.parametrize(
    ("condition", "error"),
    [
        (lambda: D.custom_field(DUE) < datetime(2026, 1, 1), TypeError),
        (lambda: D.custom_field(7) == [1, 2], TypeError),
        (lambda: D.custom_field(7) == None, TypeError),  # noqa: E711
        (lambda: D.custom_field(7).is_in(1, {2}), TypeError),
        (lambda: D.custom_field(7).is_in(math.nan), ValueError),
        (lambda: D.custom_field(7) > math.inf, ValueError),
        (lambda: D.custom_field(7).contains(""), ValueError),
        (lambda: D.custom_field(7).contains(1), TypeError),
        (lambda: D.custom_field(7).is_in(), ValueError),
        (lambda: D.custom_field(7).links_to(), ValueError),
        (lambda: D.custom_field(7).links_to("1"), TypeError),
        (lambda: D.custom_field("Due"), TypeError),
    ],
)
def test_invalid_values(
    condition: Callable[[], object], error: type[Exception]
) -> None:
    """Values of the wrong type or empty ones are rejected."""
    with pytest.raises(error):
        condition()


def test_ordering() -> None:
    """A custom field sorts by its value and must be the only sort key."""
    assert D.custom_field(DUE).asc() == Ordering("custom_field_7")
    assert str(D.custom_field(7).desc()) == "-custom_field_7"
    assert D.custom_field(DUE).asc().exclusive
    assert Ordering("custom_field_7", descending=True).exclusive
    assert not D.created.asc().exclusive
    assert repr(D.custom_field(DUE).desc()) == (
        "Ordering(key='custom_field_7', descending=True)"
    )


def test_order_by_custom_field_alone(client: PaperlessClient) -> None:
    """Paperless-ngx sorts by a custom field only as the only sort key."""
    client.documents.order_by(lambda d: d.custom_field(DUE).desc())
    client.documents.order_by(lambda d: (d.custom_field(DUE).asc(),))

    with pytest.raises(ValueError, match="only sort key, got custom_field_7, -id"):
        client.documents.order_by(lambda d: (d.custom_field(DUE).asc(), d.id.desc()))
    with pytest.raises(ValueError, match="only sort key"):
        client.documents.order_by(lambda d: (d.id, Ordering("custom_field_7")))


def test_value_repr_and_hash() -> None:
    """The value of a custom field shows its ID and can be hashed."""
    value = D.custom_field(DUE)

    assert repr(value) == "CustomFieldValue(7)"
    assert isinstance(value, CustomFieldValue)
    assert hash(value) == hash(value)


async def test_query_sends_custom_field_query(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Queries send the custom field query and the sort key."""
    paperless.reply(
        "/api/documents/", {"count": 0, "next": None, "previous": None, "results": []}
    )

    query = (
        client.documents.where(lambda d: d.is_in_inbox)
        .where(
            lambda d: (
                (d.custom_field(DUE) < date(2026, 12, 12))
                | ~d.custom_field(DUE).exists()
            )
        )
        .where(lambda d: d.custom_field(PAID) == False)  # noqa: E712
        .order_by(lambda d: d.custom_field(DUE).asc())
    )
    assert await query.to_list() == []
    assert await query.count() == 0

    listed, counted = paperless.requests
    assert json.loads(listed.query["custom_field_query"]) == [
        "AND",
        [
            ["OR", [[7, "lt", "2026-12-12"], ["NOT", [7, "exists", True]]]],
            [9, "exact", False],
        ],
    ]
    assert listed.query["is_in_inbox"] == "true"
    assert listed.query["ordering"] == "custom_field_7"
    assert counted.query["custom_field_query"] == listed.query["custom_field_query"]
