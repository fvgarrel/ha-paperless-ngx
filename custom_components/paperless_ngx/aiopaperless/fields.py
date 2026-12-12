"""Fields that queries filter and sort by, such as DocumentFields.

A query passes the fields of its model to the lambdas of where() and
order_by(), for example ``client.documents.where(lambda d: d.created >=
date(2026, 1, 1))``. Every field offers only the filters and the sorting that
Paperless-ngx supports for it, and builds a Condition with the query
parameters the server expects.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
import json
import math
from typing import Any, Final, Literal, Never, NoReturn, overload, override

from .models import (
    Correspondent,
    CustomField,
    CustomFieldDataType,
    Document,
    DocumentType,
    HasId,
    JsonValue,
    Tag,
    id_of,
)

# How a filter combines with another filter of the same query parameter:
# - "single": the values must be equal.
# - "all": IDs that must all be present, or all be absent; the lists are joined.
# - "any": IDs one of which a single value must be; the lists are intersected.
# - "once": IDs one of which a list must contain; Paperless-ngx cannot express
#   two of them, so they must be equal.
# - "lower" and "upper": bounds of a range; the stricter bound is kept.
# - "query": a custom field query; the queries are joined with AND.
type _Merge = Literal["single", "all", "any", "once", "lower", "upper", "query"]

# Query parameter of conditions on the values of custom fields.
CUSTOM_FIELD_QUERY: Final = "custom_field_query"
# Prefix of the sort keys of custom field values, followed by the field ID.
CUSTOM_FIELD_ORDERING_PREFIX: Final = "custom_field_"


@dataclass(frozen=True, slots=True)
class Filter:
    """One query parameter of a condition."""

    name: str
    value: str | tuple[int, ...]
    merge: _Merge = "single"
    # The value of a bound as a number (dates as ordinals), to compare bounds.
    bound: int | None = field(default=None, compare=False, repr=False)
    # Whether the server lists an object once per matching related object,
    # such as a document once per tag whose name matches.
    repeats: bool = field(default=False, compare=False, repr=False)


class Condition:
    """A filter of a query, built by the fields passed to where().

    Combine conditions with ``&``; several calls of where() do the same.
    Paperless-ngx has no OR between filters, so there is no ``|``, except
    for conditions on the values of custom fields (CustomFieldCondition).
    A condition has no truth value, so ``and`` and ``or`` raise TypeError.
    """

    __slots__ = ("_filters",)

    def __init__(self, *filters: Filter) -> None:
        """Initialize the condition with its query parameters."""
        self._filters = filters

    @property
    def filters(self) -> tuple[Filter, ...]:
        """Return the query parameters of the condition."""
        return self._filters

    def __and__(self, other: Condition) -> Condition:
        """Return a condition that requires both conditions."""
        if not isinstance(other, Condition):
            return NotImplemented
        return Condition(*self._filters, *other.filters)

    def __bool__(self) -> NoReturn:  # pylint: disable=invalid-bool-returned
        """Reject the use as a boolean, for example in ``a and b``."""
        msg = (
            "A condition has no truth value; combine conditions with & instead of 'and'"
        )
        raise TypeError(msg)

    @override
    def __repr__(self) -> str:
        """Return the query parameters of the condition."""
        return f"{type(self).__name__}({', '.join(map(repr, self._filters))})"


def compile_conditions(
    conditions: Iterable[Condition],
) -> dict[str, str | tuple[int, ...]] | None:
    """Return the query parameters of conditions that must all be met.

    Returns None if no object can match, for example for is_in() without
    IDs: Paperless-ngx ignores an empty list and would return every object.
    Raises ValueError if two conditions contradict each other, or if
    Paperless-ngx cannot express them together.
    """
    filters: dict[str, Filter] = {}
    for condition in conditions:
        for item in condition.filters:
            old = filters.get(item.name)
            filters[item.name] = item if old is None else _merge(old, item)
    params: dict[str, str | tuple[int, ...]] = {}
    for name, item in filters.items():
        if item.value == ():
            if item.merge in ("any", "once"):
                return None
            # Has all or none of no objects: no restriction.
            continue
        params[name] = item.value
    return params


def _merge(old: Filter, new: Filter) -> Filter:
    """Return one filter that combines two filters of the same parameter."""
    if old.merge == "query" and isinstance(old.value, str):
        # Both are custom field queries built by CustomFieldCondition.
        expression = _combine("AND", json.loads(old.value), json.loads(str(new.value)))
        return replace(old, value=_dump(expression))
    if isinstance(old.value, tuple) and isinstance(new.value, tuple):
        if old.merge == "all":
            return replace(old, value=tuple(sorted({*old.value, *new.value})))
        if old.merge == "any":
            return replace(old, value=tuple(sorted({*old.value} & {*new.value})))
    if old.bound is not None and new.bound is not None:
        # Only lower and upper bounds have a bound.
        if old.merge == "lower":
            return new if new.bound > old.bound else old
        return new if new.bound < old.bound else old
    if old.value != new.value:
        msg = (
            f"Conflicting conditions for {old.name}: {old.value!r} and "
            f"{new.value!r}; Paperless-ngx takes one value per filter"
        )
        raise ValueError(msg)
    return old


@dataclass(frozen=True, slots=True)
class Ordering:
    """A sort key of a query, built by asc() or desc() of a field."""

    key: str
    descending: bool = False

    @property
    def exclusive(self) -> bool:
        """Return whether Paperless-ngx can sort by the key only alone.

        That is the value of a custom field, which the server recognizes by
        the prefix of its key.
        """
        return self.key.startswith(CUSTOM_FIELD_ORDERING_PREFIX)

    @override
    def __str__(self) -> str:
        """Return the sort key the way Paperless-ngx expects it."""
        return f"-{self.key}" if self.descending else self.key


def _int_value(value: object) -> int:
    """Return a whole number, and reject everything else."""
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"Expected a whole number, got {value!r}"
        raise TypeError(msg)
    return value


def _text_value(text: object) -> str:
    """Return a text to search for, and reject empty texts.

    Paperless-ngx strips the text and ignores an empty one, which would
    match every object.
    """
    if not isinstance(text, str):
        msg = f"Expected a text, got {text!r}"
        raise TypeError(msg)
    if not text.strip():
        msg = "The text is empty; Paperless-ngx would ignore the filter"
        raise ValueError(msg)
    return text


def _ids_of(items: Iterable[int | HasId]) -> tuple[int, ...]:
    """Return the sorted IDs of IDs or objects, without duplicates."""
    return tuple(sorted({id_of(item) for item in items}))


def _unsupported(target: object, operator: str) -> NoReturn:
    """Raise TypeError for an operator a field does not support."""
    msg = f"Paperless-ngx cannot filter {target!r} with {operator}"
    raise TypeError(msg)


class Field:
    """Base class of a field that queries filter by."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        """Initialize the field with the name of its query parameters."""
        self._name = name

    def _condition(
        self, lookup: str, value: str, merge: _Merge = "single"
    ) -> Condition:
        """Return a condition on the query parameter of a lookup."""
        name = f"{self._name}__{lookup}" if lookup else self._name
        return Condition(Filter(name, value, merge))

    def _bound(self, lookup: str, value: str, bound: int) -> Condition:
        """Return a condition on a bound of a range, such as gte or lt."""
        merge: _Merge = "lower" if lookup.endswith(("gt", "gte")) else "upper"
        return Condition(Filter(f"{self._name}__{lookup}", value, merge, bound))

    def _ids_condition(
        self, lookup: str, items: Iterable[int | HasId], merge: _Merge
    ) -> Condition:
        """Return a condition on a comma-separated list of IDs."""
        return Condition(Filter(f"{self._name}__{lookup}", _ids_of(items), merge))

    @override
    def __repr__(self) -> str:
        """Return the type and the name of the field."""
        return f"{type(self).__name__}({self._name!r})"


class SortableField(Field):
    """A field that queries can sort by."""

    __slots__ = ()

    def asc(self) -> Ordering:
        """Sort in ascending order."""
        return Ordering(self._name)

    def desc(self) -> Ordering:
        """Sort in descending order."""
        return Ordering(self._name, descending=True)


class IdField(Field):
    """The ID of an object."""

    __slots__ = ()

    @override
    def __eq__(self, other: int | HasId) -> Condition:  # type: ignore[override]
        """Match the object with the ID."""
        return self._condition("", str(id_of(other)))

    @override
    def __ne__(self, other: Never) -> NoReturn:  # type: ignore[override]
        """Reject !=, which Paperless-ngx does not support for IDs."""
        _unsupported(self, "!=")

    __hash__ = Field.__hash__

    def is_in(self, *ids: int | HasId) -> Condition:
        """Match the objects with one of the IDs, none if there are none."""
        return self._ids_condition("in", ids, "any")


class SortableIdField(IdField, SortableField):
    """The ID of an object that queries can sort by."""

    __slots__ = ()


class TextField(Field):
    """A text field. Paperless-ngx compares texts case-insensitively."""

    __slots__ = ()

    def contains(self, text: str) -> Condition:
        """Match texts that contain the text."""
        return self._condition("icontains", _text_value(text))

    def startswith(self, text: str) -> Condition:
        """Match texts that start with the text."""
        return self._condition("istartswith", _text_value(text))

    def endswith(self, text: str) -> Condition:
        """Match texts that end with the text."""
        return self._condition("iendswith", _text_value(text))

    def equals(self, text: str) -> Condition:
        """Match texts that are equal to the text."""
        return self._condition("iexact", _text_value(text))


class SortableTextField(TextField, SortableField):
    """A text field that queries can sort by."""

    __slots__ = ()


class MimeTypeField(Field):
    """The MIME type of a document."""

    __slots__ = ()

    def contains(self, text: str) -> Condition:
        """Match MIME types that contain the text, case-insensitively."""
        return self._condition("", _text_value(text))


class NumberField(SortableField):
    """A whole number that can be empty, such as the archive serial number."""

    __slots__ = ()

    def _compare(self, lookup: str, value: int) -> Condition:
        """Return a condition on a bound of the number."""
        number = _int_value(value)
        return self._bound(lookup, str(number), number)

    @override
    def __eq__(self, other: int) -> Condition:  # type: ignore[override]
        """Match the number."""
        return self._condition("", str(_int_value(other)))

    @override
    def __ne__(self, other: Never) -> NoReturn:  # type: ignore[override]
        """Reject !=, which Paperless-ngx does not support for numbers."""
        _unsupported(self, "!=")

    __hash__ = Field.__hash__

    def __gt__(self, other: int) -> Condition:
        """Match numbers greater than the number."""
        return self._compare("gt", other)

    def __ge__(self, other: int) -> Condition:
        """Match numbers greater than or equal to the number."""
        return self._compare("gte", other)

    def __lt__(self, other: int) -> Condition:
        """Match numbers less than the number."""
        return self._compare("lt", other)

    def __le__(self, other: int) -> Condition:
        """Match numbers less than or equal to the number."""
        return self._compare("lte", other)

    def is_null(self) -> Condition:
        """Match objects without a number."""
        return self._condition("isnull", "true")

    def is_not_null(self) -> Condition:
        """Match objects with a number."""
        return self._condition("isnull", "false")


def _date_value(value: object) -> date:
    """Return a date, and reject a datetime and everything else."""
    if not isinstance(value, date) or isinstance(value, datetime):
        msg = f"Expected a date without a time, got {value!r}"
        raise TypeError(msg)
    return value


class DateField(SortableField):
    """A date without a time, such as the date a document was created."""

    __slots__ = ()

    def _compare(self, lookup: str, value: date) -> Condition:
        """Return a condition on a bound of the date."""
        day = _date_value(value)
        return self._bound(lookup, day.isoformat(), day.toordinal())

    @override
    def __eq__(self, other: date) -> Condition:  # type: ignore[override]
        """Match the date."""
        # Paperless-ngx has no exact lookup for dates.
        return self._compare("gte", other) & self._compare("lte", other)

    @override
    def __ne__(self, other: Never) -> NoReturn:  # type: ignore[override]
        """Reject !=, which Paperless-ngx does not support for dates."""
        _unsupported(self, "!=")

    __hash__ = Field.__hash__

    def __gt__(self, other: date) -> Condition:
        """Match dates after the date."""
        return self._compare("gt", other)

    def __ge__(self, other: date) -> Condition:
        """Match dates on or after the date."""
        return self._compare("gte", other)

    def __lt__(self, other: date) -> Condition:
        """Match dates before the date."""
        return self._compare("lt", other)

    def __le__(self, other: date) -> Condition:
        """Match dates on or before the date."""
        return self._compare("lte", other)


class DateTimeField(SortableField):
    """A point in time, such as the time a document was added.

    Compared with a date, only the date in the time zone of the server
    counts. A datetime without a time zone is in the time zone of the server.
    """

    __slots__ = ()

    def _compare(self, lookup: str, value: object) -> Condition:
        """Return a condition for a datetime, or for the date part."""
        if isinstance(value, datetime):
            # Times with and without a time zone cannot be compared, so
            # bounds of times are not merged.
            return self._condition(lookup, value.isoformat())
        if not isinstance(value, date):
            msg = f"Expected a date or a datetime, got {value!r}"
            raise TypeError(msg)
        return self._bound(f"date__{lookup}", value.isoformat(), value.toordinal())

    def __gt__(self, other: date) -> Condition:
        """Match times after the time, or after the date."""
        return self._compare("gt", other)

    def __ge__(self, other: date) -> Condition:
        """Match times at or after the time, or on or after the date."""
        return self._compare("gte", other)

    def __lt__(self, other: date) -> Condition:
        """Match times before the time, or before the date."""
        return self._compare("lt", other)

    def __le__(self, other: date) -> Condition:
        """Match times at or before the time, or on or before the date."""
        return self._compare("lte", other)


class BoolField(Condition):
    """A yes or no filter. It is a condition itself; ``~`` negates it."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        """Initialize the filter with the name of its query parameter."""
        super().__init__(Filter(name, "true"))
        self._name = name

    def __invert__(self) -> Condition:
        """Return the negated condition."""
        return Condition(Filter(self._name, "false"))

    @override
    def __repr__(self) -> str:
        """Return the type and the name of the filter."""
        return f"{type(self).__name__}({self._name!r})"


class RelationField[RefT: HasId](Field):
    """A reference to another object, such as the correspondent of a document.

    Every method takes IDs or the objects themselves.
    """

    __slots__ = ()

    @override
    def __eq__(self, other: int | RefT) -> Condition:  # type: ignore[override]
        """Match objects that refer to the object."""
        return self._condition("id", str(id_of(other)))

    @override
    def __ne__(self, other: int | RefT) -> Condition:  # type: ignore[override]
        """Match objects that refer to another object or to none."""
        return self._ids_condition("id__none", [other], "all")

    __hash__ = Field.__hash__

    def is_in(self, *refs: int | RefT) -> Condition:
        """Match objects that refer to one of the objects, none if there are none."""
        return self._ids_condition("id__in", refs, "any")

    def not_in(self, *refs: int | RefT) -> Condition:
        """Match objects that refer to none of the objects, or to no object."""
        return self._ids_condition("id__none", refs, "all")

    def is_null(self) -> Condition:
        """Match objects that refer to no object."""
        return self._condition("isnull", "true")

    def is_not_null(self) -> Condition:
        """Match objects that refer to an object."""
        return self._condition("isnull", "false")


class NamedRelationField[RefT: HasId](RelationField[RefT]):
    """A reference to a named object, such as a correspondent."""

    __slots__ = ("_object_name",)

    def __init__(self, name: str) -> None:
        """Initialize the field with the name of its query parameters."""
        super().__init__(name)
        self._object_name = SortableTextField(f"{name}__name")

    @property
    def name(self) -> SortableTextField:
        """Return the name of the referenced object."""
        return self._object_name


class OwnerField(RelationField[Never], SortableField):
    """The user who owns an object, referenced by the ID of the user."""

    __slots__ = ()


class _ObjectListField[RefT: HasId](Field):
    """A list of references, such as the tags of a document."""

    __slots__ = ("_has_any",)

    def __init__(self, name: str, has_any: str) -> None:
        """Initialize the field with its query parameters."""
        super().__init__(name)
        self._has_any = has_any

    def contains(self, *refs: int | RefT) -> Condition:
        """Match objects that have all of the objects."""
        return self._ids_condition("id__all", refs, "all")

    def contains_any(self, *refs: int | RefT) -> Condition:
        """Match objects that have one of the objects, none if there are none.

        Paperless-ngx cannot combine two of these conditions on the same
        field, unless one of them has a single object.
        """
        ids = _ids_of(refs)
        if len(ids) == 1:
            # Has one of one object: has it, which combines with contains().
            return Condition(Filter(f"{self._name}__id__all", ids, "all"))
        return Condition(Filter(f"{self._name}__id__in", ids, "once"))

    def contains_none(self, *refs: int | RefT) -> Condition:
        """Match objects that have none of the objects."""
        return self._ids_condition("id__none", refs, "all")

    def is_empty(self) -> Condition:
        """Match objects without any of these objects."""
        return Condition(Filter(self._has_any, "false"))

    def is_not_empty(self) -> Condition:
        """Match objects with at least one of these objects."""
        return Condition(Filter(self._has_any, "true"))


class _TagNameField(TextField):
    """The names of the tags of a document.

    Paperless-ngx lists a document once per tag whose name matches.
    """

    __slots__ = ()

    @override
    def _condition(
        self, lookup: str, value: str, merge: _Merge = "single"
    ) -> Condition:
        """Return a condition whose objects the server can list repeatedly."""
        condition = super()._condition(lookup, value, merge)
        return Condition(*(replace(item, repeats=True) for item in condition.filters))


class TagsField(_ObjectListField[Tag]):
    """The tags of a document."""

    __slots__ = ("_tag_name",)

    def __init__(self) -> None:
        """Initialize the field."""
        super().__init__("tags", "is_tagged")
        self._tag_name = _TagNameField("tags__name")

    @property
    def name(self) -> TextField:
        """Return the names of the tags; a condition matches if one matches."""
        return self._tag_name


class CustomFieldsField(_ObjectListField[CustomField]):
    """The custom fields on a document, with or without a value."""

    __slots__ = ()

    def __init__(self) -> None:
        """Initialize the field."""
        super().__init__("custom_fields", "has_custom_fields")


type _Expression = list[Any]

# Operators of custom field queries that Paperless-ngx supports per data type.
_BASIC: Final = frozenset({"exact", "in", "isnull", "exists"})
_TEXT: Final = frozenset({"icontains", "istartswith", "iendswith"})
_ARITHMETIC: Final = frozenset({"gt", "gte", "lt", "lte"})
_CUSTOM_FIELD_OPERATORS: Final[Mapping[CustomFieldDataType, frozenset[str]]] = {
    CustomFieldDataType.STRING: _BASIC | _TEXT,
    CustomFieldDataType.URL: _BASIC | _TEXT,
    CustomFieldDataType.LONG_TEXT: _BASIC | _TEXT,
    CustomFieldDataType.DATE: _BASIC | _ARITHMETIC,
    CustomFieldDataType.BOOLEAN: _BASIC,
    CustomFieldDataType.INTEGER: _BASIC | _ARITHMETIC,
    CustomFieldDataType.FLOAT: _BASIC | _ARITHMETIC,
    CustomFieldDataType.MONETARY: _BASIC | _TEXT | _ARITHMETIC,
    # exact and in take lists of document IDs, which conditions cannot build.
    CustomFieldDataType.DOCUMENT_LINK: frozenset({"isnull", "exists", "contains"}),
    CustomFieldDataType.SELECT: _BASIC,
}

# A value to compare the values of custom fields with; bool is an int.
type CustomFieldQueryValue = str | int | float | date


def _dump(expression: _Expression) -> str:
    """Return a custom field query as the server expects it."""
    return json.dumps(expression, separators=(",", ":"))


def _is_logical(expression: _Expression, operator: str) -> bool:
    """Return whether an expression joins others with an operator.

    Logical expressions have two items, conditions on a field three.
    """
    return len(expression) == 2 and expression[0] == operator


def _combine(operator: str, *expressions: _Expression) -> _Expression:
    """Join custom field queries with AND or OR.

    Joins of the same operator are not nested, and a query that is already
    part of the join is left out, since the server limits the number of
    conditions.
    """
    parts: list[_Expression] = []
    for expression in expressions:
        for part in (
            expression[1] if _is_logical(expression, operator) else [expression]
        ):
            if part not in parts:
                parts.append(part)
    return parts[0] if len(parts) == 1 else [operator, parts]


def _query_value(value: object) -> JsonValue:
    """Return a value of a custom field query, with dates as ISO texts."""
    if isinstance(value, datetime):
        msg = f"Expected a date without a time, got {value!r}"
        raise TypeError(msg)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        msg = f"Expected a finite number, got {value!r}"
        raise ValueError(msg)
    if not isinstance(value, str | int | float):
        msg = f"Expected a text, a number, a boolean or a date, got {value!r}"
        raise TypeError(msg)
    return value


class CustomFieldCondition(Condition):
    """A condition on the values of custom fields, built by custom_field().

    Paperless-ngx evaluates these conditions as one custom field query, so
    they can be joined with ``|`` (or) and negated with ``~``, unlike other
    conditions. ``&`` with another condition on custom field values gives a
    condition on custom field values, with other conditions a Condition.
    """

    __slots__ = ("_expression",)

    def __init__(self, expression: _Expression) -> None:
        """Initialize the condition with its custom field query."""
        super().__init__(Filter(CUSTOM_FIELD_QUERY, _dump(expression), "query"))
        self._expression = expression

    @overload
    def __and__(self, other: CustomFieldCondition) -> CustomFieldCondition: ...

    @overload
    def __and__(self, other: Condition) -> Condition: ...

    @override
    def __and__(self, other: Condition) -> Condition:
        """Return a condition that requires both conditions."""
        if isinstance(other, CustomFieldCondition):
            return CustomFieldCondition(
                _combine("AND", self._expression, other._expression)
            )
        return super().__and__(other)

    def __or__(self, other: CustomFieldCondition) -> CustomFieldCondition:
        """Return a condition that requires one of the conditions."""
        if not isinstance(other, CustomFieldCondition):
            return NotImplemented
        return CustomFieldCondition(_combine("OR", self._expression, other._expression))

    def __invert__(self) -> CustomFieldCondition:
        """Return a condition that requires the condition not to be met.

        Documents without the custom field meet the negated condition of a
        value, for example ``~(d.custom_field(due) < date(2026, 1, 1))``.
        """
        if _is_logical(self._expression, "NOT"):
            return CustomFieldCondition(self._expression[1])
        return CustomFieldCondition(["NOT", self._expression])


class CustomFieldValue:
    """The value of a custom field on a document, from custom_field().

    With a CustomField, the operators are checked against its data type,
    and those Paperless-ngx does not support for it raise TypeError. With
    an ID, the server checks them. The server also checks the values and
    rejects those of the wrong type; texts also work for dates, such as
    "today" since Paperless-ngx 3.4. A condition on a value matches neither
    documents without the field nor documents with the field but without a
    value; ``~`` and ``!=`` match both.
    """

    __slots__ = ("_data_type", "_id")

    def __init__(self, custom_field: int | CustomField) -> None:
        """Initialize the value of a custom field, by the field or its ID."""
        self._id = id_of(custom_field)
        self._data_type = (
            custom_field.data_type if isinstance(custom_field, CustomField) else None
        )

    def _condition(self, operator: str, value: JsonValue) -> CustomFieldCondition:
        """Return a condition with an operator of custom field queries."""
        supported = (
            None
            if self._data_type is None
            else _CUSTOM_FIELD_OPERATORS.get(self._data_type)
        )
        if supported is not None and operator not in supported:
            msg = (
                f"Paperless-ngx cannot filter custom fields of type "
                f"{self._data_type} with {operator}"
            )
            raise TypeError(msg)
        return CustomFieldCondition([self._id, operator, value])

    @override
    def __eq__(self, other: CustomFieldQueryValue) -> CustomFieldCondition:  # type: ignore[override]
        """Match documents whose value of the field is the value.

        Unlike equals() of other text fields, texts are compared with case.
        """
        return self._condition("exact", _query_value(other))

    @override
    def __ne__(self, other: CustomFieldQueryValue) -> CustomFieldCondition:  # type: ignore[override]
        """Match documents with another value, without a value or without the field."""
        return ~self.__eq__(other)

    __hash__ = object.__hash__

    def __bool__(self) -> NoReturn:  # pylint: disable=invalid-bool-returned
        """Reject the use as a boolean, for example in ``a and b``."""
        msg = "The value of a custom field has no truth value; build a condition"
        raise TypeError(msg)

    def __gt__(self, other: CustomFieldQueryValue) -> CustomFieldCondition:
        """Match values greater than the value, or dates after the date."""
        return self._condition("gt", _query_value(other))

    def __ge__(self, other: CustomFieldQueryValue) -> CustomFieldCondition:
        """Match values greater than or equal to the value."""
        return self._condition("gte", _query_value(other))

    def __lt__(self, other: CustomFieldQueryValue) -> CustomFieldCondition:
        """Match values less than the value, or dates before the date."""
        return self._condition("lt", _query_value(other))

    def __le__(self, other: CustomFieldQueryValue) -> CustomFieldCondition:
        """Match values less than or equal to the value."""
        return self._condition("lte", _query_value(other))

    def is_in(self, *values: CustomFieldQueryValue) -> CustomFieldCondition:
        """Match values that are one of the values, such as select options.

        Raises ValueError without values, which Paperless-ngx rejects.
        """
        if not values:
            msg = "is_in() of a custom field needs at least one value"
            raise ValueError(msg)
        return self._condition("in", [_query_value(value) for value in values])

    def contains(self, text: str) -> CustomFieldCondition:
        """Match texts that contain the text, case-insensitively."""
        return self._condition("icontains", _text_value(text))

    def startswith(self, text: str) -> CustomFieldCondition:
        """Match texts that start with the text, case-insensitively."""
        return self._condition("istartswith", _text_value(text))

    def endswith(self, text: str) -> CustomFieldCondition:
        """Match texts that end with the text, case-insensitively."""
        return self._condition("iendswith", _text_value(text))

    def links_to(self, *documents: int | Document) -> CustomFieldCondition:
        """Match document links that contain all of the documents.

        Raises ValueError without documents.
        """
        if not documents:
            msg = "links_to() needs at least one document"
            raise ValueError(msg)
        return self._condition("contains", list(_ids_of(documents)))

    def is_null(self) -> CustomFieldCondition:
        """Match documents that have the field without a value."""
        return self._condition("isnull", True)

    def is_not_null(self) -> CustomFieldCondition:
        """Match documents that have the field with a value."""
        return self._condition("isnull", False)

    def exists(self) -> CustomFieldCondition:
        """Match documents that have the field, with or without a value.

        ``~d.custom_field(due).exists()`` matches documents without it.
        """
        return self._condition("exists", True)

    def asc(self) -> Ordering:
        """Sort by the value in ascending order.

        Documents without the field come last. Documents with the field but
        without a value sort as the database sorts empty values. Paperless-ngx
        sorts by a custom field only as the only sort key.
        """
        return Ordering(f"{CUSTOM_FIELD_ORDERING_PREFIX}{self._id}")

    def desc(self) -> Ordering:
        """Sort by the value in descending order; see asc()."""
        return Ordering(f"{CUSTOM_FIELD_ORDERING_PREFIX}{self._id}", descending=True)

    @override
    def __repr__(self) -> str:
        """Return the type and the ID of the custom field."""
        return f"{type(self).__name__}({self._id})"


class NamedObjectFields:
    """Fields of correspondents, document types, custom fields and tags."""

    id: Final = IdField("id")
    name: Final = SortableTextField("name")


class TagFields(NamedObjectFields):
    """Fields of tags."""

    # Tags without a parent tag.
    is_root: Final = BoolField("is_root")


class DocumentFields:
    """Fields of documents."""

    id: Final = SortableIdField("id")
    title: Final = SortableTextField("title")
    content: Final = TextField("content")
    original_file_name: Final = TextField("original_filename")
    mime_type: Final = MimeTypeField("mime_type")
    correspondent: Final = NamedRelationField[Correspondent]("correspondent")
    document_type: Final = NamedRelationField[DocumentType]("document_type")
    # The client has no model for storage paths yet, so only IDs are taken.
    storage_path: Final = NamedRelationField[Never]("storage_path")
    owner: Final = OwnerField("owner")
    tags: Final = TagsField()
    custom_fields: Final = CustomFieldsField()
    created: Final = DateField("created")
    added: Final = DateTimeField("added")
    modified: Final = DateTimeField("modified")
    archive_serial_number: Final = NumberField("archive_serial_number")
    # Documents with at least one inbox tag.
    is_in_inbox: Final = BoolField("is_in_inbox")

    @staticmethod
    def custom_field(custom_field: int | CustomField) -> CustomFieldValue:
        """Return the value of a custom field, by the field or its ID.

        Conditions on it can be joined with ``|`` and negated with ``~``,
        for example ``(d.custom_field(due) < date.today()) |
        ~d.custom_field(due).exists()``.
        """
        return CustomFieldValue(custom_field)
