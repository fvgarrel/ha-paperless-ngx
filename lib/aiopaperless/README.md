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
| `initialize()` | `GET /api/`, reads `X-Api-Version` and `X-Version` and picks the API version |
| `statistics()` | `GET /api/statistics/` |
| `status()` | `GET /api/status/` (needs the system status permission) |
| `remote_version()` | `GET /api/remote_version/` |
| `next_asn()` | `GET /api/documents/next_asn/` |

API versions 9 and 10 are supported. `initialize()` asks the server without a version and then uses the
newest version both sides support: 9 for Paperless-ngx 2.x, 10 for 3.x. All later requests send it as
`Accept: application/json; version=<n>`. The endpoint methods call `initialize()` themselves if needed.

`PaperlessClient` raises `ValueError` if the URL is not an absolute `http` or `https` URL.

## Errors

All exceptions derive from `PaperlessError` and carry `status` and `detail`:
`PaperlessConnectionError` (with `PaperlessTimeoutError`), `PaperlessAuthenticationError`
(with `PaperlessInvalidTokenError` and `PaperlessInactiveUserError`), `PaperlessForbiddenError`,
`PaperlessNotFoundError`, `PaperlessUnsupportedVersionError` and `PaperlessResponseError`.

## Tests

The tests run against a local aiohttp server and do not use the Home Assistant test plugin:

```shell
pytest -c lib/aiopaperless/pyproject.toml lib/aiopaperless/tests
```
