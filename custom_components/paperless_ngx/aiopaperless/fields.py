"""Fields that queries filter and sort by, such as DocumentFields.

A query passes the fields of its model to the lambdas of where() and
order_by(), for example ``client.documents.where(lambda d: d.created >=
date(2026, 1, 1))``. Every field offers only the filters and the sorting that
Paperless-ngx supports for it, and builds a Condition with the query
parameters the server expects.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Final, Literal, Never, NoReturn, Protocol, override

from .models import Correspondent, CustomField, DocumentType, Tag

# How a filter combines with another filter of the same query parameter:
# - "single": the values must be equal.
# - "all": IDs that must all be present, or all be absent; the lists are joined.
# - "any": IDs one of which a single value must be; the lists are intersected.
# - "once": IDs one of which a list must contain; Paperless-ngx cannot express
#   two of them, so they must be equal.
# - "lower" and "upper": bounds of a range; the stricter bound is kept.
type _Merge = Literal["single", "all", "any", "once", "lower", "upper"]


class _HasId(Protocol):
    """An object with an ID, such as a tag or a correspondent."""

    @property
    def id(self) -> int:
        """Return the ID of the object."""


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
    Paperless-ngx has no OR between filters, so there is no ``|``.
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

    @override
    def __str__(self) -> str:
        """Return the sort key the way Paperless-ngx expects it."""
        return f"-{self.key}" if self.descending else self.key


def id_of(item: int | _HasId) -> int:
    """Return an ID, or the ID of an object such as a tag."""
    item_id = item if isinstance(item, int) else getattr(item, "id", None)
    if isinstance(item_id, bool) or not isinstance(item_id, int):
        msg = f"Expected an ID or an object with an ID, got {item!r}"
        raise TypeError(msg)
    return item_id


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


def _ids_of(items: Iterable[int | _HasId]) -> tuple[int, ...]:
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
        self, lookup: str, items: Iterable[int | _HasId], merge: _Merge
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
    def __eq__(self, other: int | _HasId) -> Condition:  # type: ignore[override]
        """Match the object with the ID."""
        return self._condition("", str(id_of(other)))

    @override
    def __ne__(self, other: Never) -> NoReturn:  # type: ignore[override]
        """Reject !=, which Paperless-ngx does not support for IDs."""
        _unsupported(self, "!=")

    __hash__ = Field.__hash__

    def is_in(self, *ids: int | _HasId) -> Condition:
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


class RelationField[RefT: _HasId](Field):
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


class NamedRelationField[RefT: _HasId](RelationField[RefT]):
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


class _ObjectListField[RefT: _HasId](Field):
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
