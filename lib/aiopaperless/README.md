# aiopaperless

Asynchronous, fully typed client for the [Paperless-ngx](https://docs.paperless-ngx.com/) REST API.

The source lives in `custom_components/paperless_ngx/aiopaperless`, so the Home Assistant integration ships it
in its release. It has no Home Assistant imports and can be published as a standalone package later.

```python
import aiohttp
from aiopaperless import PaperlessClient


async def main() -> None:
    async with aiohttp.ClientSession() as session:
        client = PaperlessClient(
            "https://paperless.example.com", "<token>", session=session
        )
        await client.initialize()  # checks connection, token and API version
        statistics = await client.statistics()
        print(statistics.documents_total, client.server_version)
```

## Queries

Collections such as `client.documents` work like a query of all their objects. `where()` takes a lambda that
gets the typed fields of the model and returns a condition; `order_by()` and `limit()` work the same way.
Queries are lazy and immutable: nothing is requested until a query is awaited or iterated, and every method
returns a new query.

```python
from datetime import date

query = (
    client.documents.where(lambda d: d.correspondent == 5)
    .where(lambda d: d.is_in_inbox & (d.created >= date(2026, 1, 1)))
    .order_by(lambda d: d.created.desc())
)
if invoice := await client.tags.where(lambda t: t.name.equals("Invoice")).first():
    query = query.where(lambda d: d.tags.contains(invoice))

print(await query.count())
async for document in query:
    print(document.title)
```

| Call | Requests |
| --- | --- |
| `count()`, `exists()` | One page with one object, `count` of the response; with a `d.tags.name` condition the IDs, see below |
| `first()`, `limit(n).to_list()` | One page with that many objects; above 100 like `to_list()`, but only as many IDs as needed |
| `to_list()`, `async for` | The first page; if there are more matches, the IDs of all matches (`fields=id`, 10,000 per page, 100 with a full-text search), then the other objects by ID (`id__in`, 100 per request), in the order of the IDs |

Fetching the IDs after the first page makes the iteration stable: Paperless-ngx pages by number, so documents
that stop matching during an `async for` loop (for example because the loop removes their inbox tag) would
otherwise move the next ones to an earlier page, which would be skipped. Every object is yielded once, and
objects deleted meanwhile are left out. Endpoints without the `fields` parameter (tags, correspondents, document
types, custom fields) are fetched page by page. A page without new objects ends the query, even if the server
reports another one.

Paperless-ngx lists a document once per tag whose name matches a `d.tags.name` condition, and counts it as
often. The iteration yields it once, and `count()` counts the IDs instead of using the `count` of the response.

Several `where()` calls, and conditions joined with `&`, must all be met. Paperless-ngx has no OR between
filters, so there is no `|`, except for conditions on [custom field values](#custom-field-values). A condition
has no truth value, so `and` and `or` raise `TypeError`.
Conditions on the same filter are merged:

- Lists that must all be present or all be absent are joined: `d.tags.contains(1)` and `d.tags.contains(2)`
  send `tags__id__all=1,2`.
- Lists of allowed IDs are intersected: `d.id.is_in(1, 2)` and `d.id.is_in(2, 3)` send `id__in=2`. If nothing
  is left, or for a condition such as `d.id.is_in()` without IDs, the query matches nothing and sends no request.
- Of two bounds of a date or a number, the stricter one is kept: `d.created >= date(2026, 1, 1)` and
  `d.created >= date(2026, 2, 1)` send `created__gte=2026-02-01`. Bounds of a `datetime` are not merged.
- `d.tags.contains_any(...)` can be used once per query; with a single tag it works like `contains()`.
- Other conditions on the same filter must be equal; contradicting ones raise `ValueError` in `where()`.

Values are checked when the condition is built: a value of the wrong type raises `TypeError`, an empty text
`ValueError`, since Paperless-ngx would ignore the filter. Wherever an ID is expected, the object works too, for
example a `Tag`.

### Document fields

| Condition | Paperless-ngx filter |
| --- | --- |
| `d.id == 4`, `d.id.is_in(1, 2)` (no `!=`) | `id`, `id__in` |
| `d.title.contains("x")`, `startswith`, `endswith`, `equals` (all case-insensitive) | `title__icontains`, `__istartswith`, `__iendswith`, `__iexact` |
| `d.content.contains("x")` (same methods) | `content__icontains` |
| `d.original_file_name.contains("x")` (same methods) | `original_filename__icontains` |
| `d.mime_type.contains("pdf")` | `mime_type` |
| `d.correspondent == 5`, `!= 5`, `.is_in(...)`, `.not_in(...)`, `.is_null()`, `.is_not_null()` | `correspondent__id`, `__id__none`, `__id__in`, `__id__none`, `correspondent__isnull` |
| `d.correspondent.name.contains("x")` (same methods as `title`) | `correspondent__name__icontains` |
| `d.document_type`, `d.storage_path` (like `correspondent`), `d.owner` (like `correspondent`, without `name`) | `document_type__id` and so on |
| `d.tags.contains(...)`, `.contains_any(...)`, `.contains_none(...)`, `.is_empty()`, `.is_not_empty()` | `tags__id__all`, `__id__in`, `__id__none`, `is_tagged` |
| `d.tags.name.contains("x")` (same methods as `title`) | `tags__name__icontains` |
| `d.custom_fields.contains(...)` and the other methods of `tags` | `custom_fields__id__all` and so on, `has_custom_fields` |
| `d.is_in_inbox`, `~d.is_in_inbox` | `is_in_inbox=true`, `false` |
| `d.created > date(...)`, `>=`, `<`, `<=`, `==` (no `!=`) | `created__gt` and so on; `==` sends `gte` and `lte` |
| `d.added >= datetime(...)` or a `date`, `>`, `<`, `<=`; the same for `d.modified` | `added__gte`; with a date `added__date__gte` |
| `d.archive_serial_number == 42`, `>`, `>=`, `<`, `<=`, `.is_null()`, `.is_not_null()` (no `!=`) | `archive_serial_number`, `__gt` and so on, `__isnull` |

`order_by()` takes a sortable field (ascending), `asc()` or `desc()`, or a tuple of them:
`order_by(lambda d: (d.added.desc(), d.id))`. Documents sort by `id`, `title`, `correspondent.name`,
`document_type.name`, `storage_path.name`, `owner`, `created`, `added`, `modified`,
`archive_serial_number` and the value of a custom field, see below.

### Custom field values

`d.custom_field(field)` takes a `CustomField` or its ID and returns its value on a document. Conditions on it
become one `custom_field_query`, which Paperless-ngx evaluates with AND, OR and NOT, so unlike other
conditions they can be joined with `|`, and negated with `~`:

```python
if due := await client.custom_fields.where(lambda f: f.name.equals("Due")).first():
    overdue_or_without_due = client.documents.where(
        lambda d: (
            (d.custom_field(due) < date(2026, 12, 12)) | ~d.custom_field(due).exists()
        )
    )
    inbox_by_due = client.documents.where(lambda d: d.is_in_inbox).order_by(
        lambda d: d.custom_field(due).asc()
    )
```

| Condition | Custom field query |
| --- | --- |
| `d.custom_field(f) == value`, `!= value` (texts with case) | `[id, "exact", value]`, `["NOT", [id, "exact", value]]` |
| `>`, `>=`, `<`, `<=` | `[id, "gt", value]` and so on (dates, numbers, monetary amounts) |
| `.is_in(a, b)` | `[id, "in", [a, b]]`, for example select options by ID or label (not for document links) |
| `.contains("x")`, `.startswith("x")`, `.endswith("x")` (case-insensitive) | `[id, "icontains", "x"]` and so on (texts, URLs, monetary values) |
| `.links_to(document, ...)` | `[id, "contains", [ids]]` (document links that contain all documents) |
| `.is_null()`, `.is_not_null()` | `[id, "isnull", true]`, `false`: the field is on the document without or with a value |
| `.exists()`, `~...exists()` | `[id, "exists", true]`, `["NOT", ...]`: the field is or is not on the document |
| `a \| b`, `a & b`, `~a` | `["OR", [a, b]]`, `["AND", [a, b]]`, `["NOT", a]` |

- Dates are sent as ISO dates; a `datetime` raises `TypeError`. Since Paperless-ngx 3.4 the server also takes
  texts such as `"today"` or `"in 30 days"` for dates.
- With a `CustomField`, the operators are checked against its data type, and those the server does not support
  for it raise `TypeError`, for example `contains()` on a date. With an ID, the server checks them. The server
  always checks the values and rejects wrong ones with `PaperlessValidationError`.
- A condition on a value matches neither documents without the field nor documents with the field but without
  a value; `~` and `!=` match both.
- `&` of two such conditions gives another one, so it can be joined with `|`; `&` with other conditions gives a
  normal condition. Several `where()` calls with custom field conditions are joined with AND. The server
  allows up to 20 conditions and 10 levels of nesting per query.
- `order_by(lambda d: d.custom_field(f).asc())` or `.desc()` sorts by the value (`ordering=custom_field_<id>`).
  Documents without the field come last in both directions; documents with the field but without a value sort
  as the database sorts empty values. Paperless-ngx sorts by a custom field only as the only sort key, so a
  tuple with another key raises `ValueError`. Without a second key, documents with the same value have no fixed
  order, so with more than 10,000 matches the IDs fetched page by page can miss some of them; narrow such
  queries down with a condition.

Document queries also have the full-text search of Paperless-ngx: `search(text)` (`text`),
`search_title(text)` (`title_search`) and `more_like(document)` (`more_like_id`). The server allows only one
of them per query.

### Fields of named objects

Tags, correspondents, document types and custom fields have `id` (`==`, `is_in()`) and `name` (text methods,
sortable). Tags also have `is_root` for tags without a parent.

The field classes are exported (`DocumentFields`, `TagFields`, `NamedObjectFields`), so conditions can also be
built outside a lambda: `DocumentFields.created >= date(2026, 1, 1)`.

## Changing documents

Documents track their changes. Change the fields of a document loaded through the client, from a query or
`documents.get()`, and call `save()`: it compares the fields with their values when the document was loaded
and sends only the changed ones in a `PATCH`. Changes inside lists count too.

```python
async for document in client.documents.where(lambda d: d.is_in_inbox):
    document.title = document.title.strip()
    document.tags.append(invoice.id)
    document.set_custom_field(due, "2026-12-31")
    await document.save(remove_inbox_tags=True)
```

| Member | Effect |
| --- | --- |
| `await document.save()` | Sends the changed fields; without a change, nothing. Afterwards the document holds the values the server returned, and they count as unchanged |
| `await document.save(remove_inbox_tags=True)` | Also removes every inbox tag and its child tags on the server, except inbox tags the changed tags add. Sends a request even without a change |
| `document.is_changed`, `document.changes` | Whether and which fields changed, as `FieldChange(old, new)` by field name |
| `document.discard_changes()` | Sets the fields back to their loaded values, without a request |
| `await document.refresh()` | Loads the document again and discards local changes |
| `await document.delete()` | Deletes the document; the server moves it to the trash |
| `document.custom_field_value(field, default=None)` | The value of a custom field, by the field or its ID; `default` if it is not on the document |
| `document.set_custom_field(field, value)`, `document.remove_custom_field(field)` | Set the value of a custom field (and add the field if it is missing), or remove the field |

- `id`, `added`, `original_file_name` and `user_can_change` cannot be changed: they are `Final` for type
  checkers, and assigning them raises `AttributeError`. Responses to changes leave out `user_can_change`, so
  `save()` keeps it.
- A field changed while `save()` waits for the server keeps its value and stays changed.
- Paperless-ngx replaces the whole list of custom fields when it changes, so `save()` sends the whole list.
  Values are JSON values, for example an ISO date text for a date field. `set_custom_field()` turns a `date`
  into an ISO date text and raises `TypeError` for values that are not JSON.
- There are no transactions and no conflict checks: Paperless-ngx has neither. Since `save()` sends only the
  changed fields, it does not overwrite changes to other fields made meanwhile; for lists such as the tags,
  the last change wins.
- A document that was not loaded through a client, such as one built with `dataclasses.replace()`, raises
  `RuntimeError` in `save()`, `refresh()` and `delete()`; its lists are copies. A deep copy (`copy.deepcopy()`)
  can be saved and tracks its own changes.
- Documents are not hashable, since they can change. Tags, correspondents, document types and custom fields
  stay frozen.

## Bulk changes

`update()` and `delete()` change every document a query matches on the server, without loading the documents.

```python
inbox_bills = client.documents.where(
    lambda d: d.is_in_inbox & (d.document_type == bill)
)
await inbox_bills.update(correspondent=bank, add_tags=[done], remove_tags=[inbox])
await client.documents.where(lambda d: d.title.contains("draft")).delete()
```

| Argument of `update()` | Paperless-ngx |
| --- | --- |
| `correspondent=`, `document_type=` (the object or its ID), `storage_path=` (its ID), `None` clears the field | `bulk_edit` with `set_correspondent`, `set_document_type`, `set_storage_path` |
| `add_tags=[...]`, `remove_tags=[...]` | `bulk_edit` with `modify_tags` |
| `set_custom_fields={field: value}`, `remove_custom_fields=[...]` | `bulk_edit` with `modify_custom_fields` |

- The IDs of the matching documents are fetched first and sent with every bulk edit. Each bulk edit thus
  changes exactly the documents the query matched, even if an earlier one changed whether they match.
  `limit()` and `order_by()` work as in any query: `documents.order_by(...).limit(10).delete()` deletes ten
  documents. If one of the documents is deleted after the IDs were fetched, the server rejects the bulk edit
  with `PaperlessValidationError`.
- A query without a condition, search or limit raises `ValueError`, so a forgotten `where()` cannot change
  every document. Pass `all_documents=True` if that is intended.
- Since Paperless-ngx 3.5 the server runs a bulk edit as a task and answers right away. `update()` and
  `delete()` wait until the task has finished (they ask `GET /api/tasks/?task_id=` with a growing pause of
  up to two seconds) and raise `PaperlessTaskError` if it failed. With `wait=False` they return as soon as
  the tasks are queued; `await client.wait_for_task(task_id)` waits later. Paperless-ngx 3.4 and older make
  the change before they answer.
- Waiting needs the permission to view tasks. Without it, the first bulk edit is queued and runs, and waiting
  raises `PaperlessForbiddenError` with a note that names the task; use `wait=False` for such users.
- Both return a `BulkResult` with the IDs of the documents (`document_ids`) and of the tasks (`task_ids`).
- Each kind of change is a bulk edit of its own, sent in the order of the table. They are not atomic: if one
  fails, the earlier ones stay, and a note on the exception names them. Another note names a queued task
  whose wait failed.
- The server checks that the user may change every matching document. If not, it rejects the bulk edit with
  `PaperlessForbiddenError` and changes nothing.
- Values of custom fields are JSON values or dates, as in `set_custom_field()`. A tag or custom field that is
  both added and removed raises `ValueError`.
- Wrap the call in `asyncio.timeout()` to limit the wait. A task that is still queued when the wait ends
  runs anyway. The notes are then on the `CancelledError`, the `__cause__` of the `TimeoutError`.

## Supported API

| Method | Endpoint |
| --- | --- |
| `initialize()` | `GET /api/profile/`, checks `X-Api-Version`, reads `X-Version` and keeps the profile in `profile` |
| `statistics()` | `GET /api/statistics/` |
| `system_status()` | `GET /api/status/` (needs the system status permission) |
| `remote_version()` | `GET /api/remote_version/` |
| `ui_settings()` | `GET /api/ui_settings/`, the only endpoint with the username (needs the permission to view UI settings) |
| `documents.where()`, `order_by()`, `limit()`, `search()`, `search_title()`, `more_like()`, `count()`, `exists()`, `first()`, `to_list()`, `async for` | `GET /api/documents/`, only the fields of `Document` (no content) |
| `documents.get(document_id)` | `GET /api/documents/<id>/` |
| `document.save(remove_inbox_tags=False)` | `PATCH /api/documents/<id>/` with the changed fields, see [Changing documents](#changing-documents) |
| `document.refresh()` | `GET /api/documents/<id>/` |
| `document.delete()` | `DELETE /api/documents/<id>/`, moves the document to the trash |
| `documents.where(...).update(...)` | `POST /api/documents/bulk_edit/` per kind of change, see [Bulk changes](#bulk-changes) |
| `documents.where(...).delete()` | `POST /api/documents/delete/`, moves the documents to the trash |
| `wait_for_task(task_id)` | `GET /api/tasks/?task_id=<id>` until the task has finished (needs the permission to view tasks) |
| `documents.next_asn()` | `GET /api/documents/next_asn/` |
| `tags`, `correspondents`, `document_types`, `custom_fields`: `where()`, `order_by()`, `limit()`, `count()`, `exists()`, `first()`, `to_list()`, `async for` | `GET /api/tags/`, `/api/correspondents/`, `/api/document_types/`, `/api/custom_fields/` (custom fields need the permission to view them) |

Every request sends `Accept: application/json; version=10`, so Paperless-ngx 3.0 or newer is required.
`initialize()` raises `PaperlessUnsupportedVersionError` for older servers.

`PaperlessClient` takes the URL of the server, with or without `/api`, or only its host or IP address, optionally
with port and path, such as `paperless.local:8000`. For a host without a scheme, `initialize()` tries `https` first
and `http` only if the server cannot be reached with `https` (`PaperlessConnectionError`, which includes TLS errors
and timeouts). If the server answers with `https`, even with an error such as an invalid token, `http` is not tried.
After `initialize()`, `base_url` and `server_url` hold the URL that worked, so an application can save `server_url`
instead of the host and does not have to try again on every start. `PaperlessClient` raises `ValueError` for anything
else, such as another scheme or an invalid port.

## Structure

- Endpoints that return a single object are methods of `PaperlessClient`, such as `statistics()`.
- Endpoints of a collection are grouped in a resource, such as `client.documents`. A new collection
  (tags, correspondents, ...) gets its own `QueryResource` subclass in `resources.py` and a class with its
  fields in `fields.py`. Every field offers only the filters and the sorting the server supports for it,
  taken from the filter sets and `ordering_fields` of the Paperless-ngx server.
- Bulk edits and the waiting for their tasks live in `bulk.py`. They send document IDs, never the filters of
  a query: the server would evaluate the filters again for every bulk edit, and before 3.6 it ignores
  filters it cannot parse.
- Queries live in `query.py`. Pages are requested by number until `next` is `null`; the absolute `next` URL is
  not followed, because behind a reverse proxy it can point to the wrong host or scheme.
- The document endpoints send `fields` so the server leaves out the large `content`. Written fields are
  added to `fields`, because the server ignores written fields that are not listed there.
- All requests go through one internal transport (`_transport.py`). It handles the session, the token,
  the API version, timeouts and the translation of errors. `request()` takes query parameters, a JSON
  body, form data (uploads) and a timeout per request, and returns the raw body, so list, write, upload
  and download endpoints need no second code path.
- Models derive from `PaperlessModel`. A field without a default is one that API version 10 always
  sends, `X | None` marks a field that can be null. Unknown fields are ignored, and text fields reject
  values that are not strings.
- Objects of a collection derive from `PaperlessEntity`. Changeable ones derive from `TrackedEntity`, which
  remembers the loaded values, saves, refreshes and deletes. `parse_model()` binds them to the transport they
  were loaded with; the remembered values and the transport are attributes of the object, not fields, so
  they are not part of `to_dict()`, `repr()` or `==`.

## Errors

All exceptions derive from `PaperlessError` and carry `status` and `detail`:
`PaperlessConnectionError` (with `PaperlessTimeoutError`), `PaperlessAuthenticationError`
(with `PaperlessInvalidTokenError` and `PaperlessInactiveUserError`), `PaperlessForbiddenError`,
`PaperlessNotFoundError`, `PaperlessUnsupportedVersionError` and `PaperlessResponseError`
(with `PaperlessValidationError`, which carries the errors by field of a rejected request in `errors`).
`PaperlessTaskError` means that a task on the server failed or was revoked; it carries `task_id`,
`task_status` and the error message of the server in `detail`.

## Tests

The tests run against a local aiohttp server and do not use the Home Assistant test plugin:

```shell
pytest -c lib/aiopaperless/pyproject.toml lib/aiopaperless/tests
```

`type_checks/` holds code that mypy checks but that never runs. It makes sure the lambdas of queries get typed
fields, and that conditions Paperless-ngx cannot run (such as `|` or `d.title == "x"`) fail to type check:

```shell
MYPYPATH=custom_components/paperless_ngx mypy lib/aiopaperless/type_checks
```
