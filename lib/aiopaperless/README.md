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

## Supported API

| Method | Endpoint |
| --- | --- |
| `initialize()` | `GET /api/profile/`, checks `X-Api-Version`, reads `X-Version` and keeps the profile in `profile` |
| `statistics()` | `GET /api/statistics/` |
| `system_status()` | `GET /api/status/` (needs the system status permission) |
| `remote_version()` | `GET /api/remote_version/` |
| `ui_settings()` | `GET /api/ui_settings/`, the only endpoint with the username (needs the permission to view UI settings) |
| `documents.next_asn()` | `GET /api/documents/next_asn/` |
| `documents.list(is_in_inbox=, ordering=)` | `GET /api/documents/`, all pages, only the fields of `Document` (no content) |
| `documents.get(document_id)` | `GET /api/documents/<id>/` |
| `documents.update(document_id, title=, tags=, custom_fields=, remove_inbox_tags=)` | `PATCH /api/documents/<id>/`, sends only the given fields; `custom_fields` replaces all custom fields of the document |
| `tags.list(ids)`, `correspondents.list(ids)`, `document_types.list(ids)`, `custom_fields.list(ids)` | `GET /api/tags/`, `/api/correspondents/`, `/api/document_types/`, `/api/custom_fields/`, all pages, only the given IDs (`id__in`) if `ids` is given (custom fields need the permission to view them) |

Every request sends `Accept: application/json; version=10`, so Paperless-ngx 3.0 or newer is required.
`initialize()` raises `PaperlessUnsupportedVersionError` for older servers.

`PaperlessClient` raises `ValueError` if the URL is not an absolute `http` or `https` URL.

## Structure

- Endpoints that return a single object are methods of `PaperlessClient`, such as `statistics()`.
- Endpoints of a collection are grouped in a resource, such as `client.documents`. A new collection
  (tags, correspondents, ...) gets its own `Resource` subclass in `resources.py`.
- List endpoints return all pages. Pages are requested by number until `next` is `null`; the absolute
  `next` URL is not followed, because behind a reverse proxy it can point to the wrong host or scheme.
- The document endpoints send `fields` so the server leaves out the large `content`. Written fields are
  added to `fields`, because the server ignores written fields that are not listed there.
- All requests go through one internal transport (`_transport.py`). It handles the session, the token,
  the API version, timeouts and the translation of errors. `request()` takes query parameters, a JSON
  body, form data (uploads) and a timeout per request, and returns the raw body, so list, write, upload
  and download endpoints need no second code path.
- Models derive from `PaperlessModel`. A field without a default is one that API version 10 always
  sends, `X | None` marks a field that can be null. Unknown fields are ignored, and text fields reject
  values that are not strings.

## Errors

All exceptions derive from `PaperlessError` and carry `status` and `detail`:
`PaperlessConnectionError` (with `PaperlessTimeoutError`), `PaperlessAuthenticationError`
(with `PaperlessInvalidTokenError` and `PaperlessInactiveUserError`), `PaperlessForbiddenError`,
`PaperlessNotFoundError`, `PaperlessUnsupportedVersionError` and `PaperlessResponseError`
(with `PaperlessValidationError`, which carries the errors by field of a rejected request in `errors`).

## Tests

The tests run against a local aiohttp server and do not use the Home Assistant test plugin:

```shell
pytest -c lib/aiopaperless/pyproject.toml lib/aiopaperless/tests
```
