# aiopaperless

Asynchronous, fully typed client for the REST API of [Paperless-ngx](https://docs.paperless-ngx.com/) 3.0 or newer.

The source lives in `custom_components/paperless_ngx/aiopaperless`, so the Home Assistant integration ships it in
its release. It has no Home Assistant imports and can be published as a standalone package later. The docstrings
describe all calls and models in detail.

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

## Connection

`PaperlessClient` takes the URL of the server, or only a host such as `paperless.local:8000`. For a host,
`initialize()` tries `https` first and then `http`; afterwards, `server_url` holds the URL that worked.

## Calls

| Method | Purpose |
| --- | --- |
| `initialize()` | Check the connection, the token and the API version |
| `statistics()`, `system_status()`, `remote_version()`, `ui_settings()` | Single objects of the API |
| `documents` | [Query](#queries), [change](#changing-documents) and [bulk change](#bulk-changes) documents, `get()` one by its ID, and `next_asn()` |
| `tags`, `correspondents`, `document_types`, `custom_fields` | Query these objects |
| `wait_for_task()` | Wait for a task on the server |

### Queries

Collections are queried with lambdas that get the typed fields of the model. A query is lazy: nothing is requested
until it is awaited (`to_list()`, `first()`, `count()`, `exists()`) or iterated.

```python
query = (
    client.documents.where(lambda d: d.is_in_inbox & (d.created >= date(2026, 1, 1)))
    .where(lambda d: d.title.contains("invoice"))
    .order_by(lambda d: d.created.desc())
    .limit(10)
)
async for document in query:
    print(document.title)
```

- The fields offer only the filters and the sorting that Paperless-ngx supports, see `fields.py`.
- Conditions are joined with `&`. Paperless-ngx has no OR between filters, so only conditions on custom field
  values, such as `d.custom_field(due) < date(2026, 12, 12)`, can be joined with `|` and negated with `~`.
- Documents also have the full-text search: `search()`, `search_title()` and `more_like()`, one per query.
- Changing documents while iterating over them does not skip others.

### Changing documents

Documents track their changes, and `save()` sends only the changed fields:

```python
document.title = "Invoice"
document.tags.append(invoice.id)
document.set_custom_field(due, date(2026, 12, 31))
await document.save(remove_inbox_tags=True)
```

There is no conflict check. Lists such as the tags are sent whole, so the last change wins.

### Bulk changes

`update()` and `delete()` change all documents a query matches, without loading them:

```python
drafts = client.documents.where(lambda d: d.title.contains("draft"))
await drafts.update(correspondent=bank, add_tags=[done], remove_tags=[inbox])
await drafts.delete()  # moves them to the trash
```

- A query without a condition raises `ValueError`, unless `all_documents=True` is passed.
- Each kind of change is a request of its own. If one fails, the earlier ones stay.
- Both wait until the server has made the change, unless `wait=False` is passed.

## Models

Models hold the fields that API version 10 sends. `X | None` marks a field that can be null, and unknown fields are
ignored.

## Errors

All errors derive from `PaperlessError`, with the HTTP `status` and the reason of the server in `detail`.

| Error | Cause |
| --- | --- |
| `PaperlessConnectionError` | The server cannot be reached or did not answer in time |
| `PaperlessAuthenticationError` | Invalid token, or an inactive or deleted user |
| `PaperlessForbiddenError` | The user lacks a permission |
| `PaperlessNotFoundError` | The object does not exist |
| `PaperlessUnsupportedVersionError` | Paperless-ngx is older than 3.0 |
| `PaperlessValidationError` | The server rejected the data, see `errors` |
| `PaperlessTaskError` | A task on the server failed or was revoked |
| `PaperlessResponseError` | Any other HTTP error or an unexpected response |

## Tests

The tests run against a local server. `type_checks/` makes sure that queries stay typed:

```shell
pytest -c lib/aiopaperless/pyproject.toml lib/aiopaperless/tests
MYPYPATH=custom_components/paperless_ngx mypy lib/aiopaperless/type_checks
```
