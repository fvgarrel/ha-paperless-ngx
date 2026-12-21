# Agent instructions

Custom integration `paperless_ngx` for Home Assistant, distributed through the Home Assistant
Marketplace (HACS repository format). It continues the `paperless_ngx` integration of Home Assistant
Core and ships its own client for the Paperless-ngx REST API, `aiopaperless`.

## Repository structure

| Path | Content |
| --- | --- |
| `custom_components/paperless_ngx/` | The integration: config and options flow, coordinators, sensor, to-do and update platforms, diagnostics, `manifest.json`, `quality_scale.yaml`, `translations/` (`en.json`, `de.json`), `icons.json` and the brand images in `brand/` |
| `custom_components/paperless_ngx/aiopaperless/` | Our async client library. It lives inside the integration so the release zip ships it |
| `lib/aiopaperless/` | Packaging of the client as a standalone wheel (`pyproject.toml`), its README, its tests and the type checks of its API (`type_checks/`) |
| `tests/` | Integration tests with `pytest-homeassistant`, Syrupy snapshots in `snapshots/`, JSON fixtures in `fixtures/` |
| `.github/workflows/` | `ci.yml` (Ruff, mypy, pylint, pytest with the pinned versions and with the minimum Home Assistant version in `hacs.json`), `validate.yml` (hassfest, Marketplace validation), `release.yml` (writes the tag version into the `manifest.json` inside `paperless_ngx.zip` and attaches the zip to the release; in the repository, `version` in `manifest.json` stays at the placeholder `0.0.0`) |
| `hacs.json` | Marketplace metadata: minimum Home Assistant version and zip release |
| `pyproject.toml` | Ruff, pylint and mypy configuration taken from Home Assistant Core, pytest and coverage settings |
| `requirements_test.txt` | Pinned Home Assistant and tool versions used by CI |

## Home Assistant standards

Always follow the Home Assistant developer documentation, guidelines and Integration Quality Scale:

- Integrations: https://contributors.home-assistant.io/core/integrations/
- Quality Scale: https://contributors.home-assistant.io/core/quality-scale/
- Tests: https://contributors.home-assistant.io/core/development/tests/

The integration is on the Platinum tier. Update `quality_scale.yaml` when a change affects a rule.

If something in this repository is outdated compared with the current documentation (new features,
APIs, dependencies or recommended patterns), propose the change, but do not make it unless asked.

## Compatibility

- Users switch from the Core integration to this one and must keep their entities. Keep the domain,
  unique IDs (`<entry_id>_<entity description key>`), entity translation keys, device identifiers and
  the config entry format stable. A change to the config entry data needs a new entry version and a
  migration.
- Only Paperless-ngx 3.0 or newer (API version 10) is supported. Do not add code for older versions.

## aiopaperless

- It is our own implementation. Do not look at, copy or adapt code from other Paperless-ngx client
  libraries. Work from the official Paperless-ngx API documentation and the Paperless-ngx server source.
- No Home Assistant imports, so the library can be published on PyPI later.
- Single-object endpoints are `PaperlessClient` methods, collections are `QueryResource` subclasses in
  `resources.py`, and every request goes through `_transport.py`. Details are in
  `lib/aiopaperless/README.md`.
- Collections are queried with lambdas: `client.documents.where(lambda d: ...)`.
  The fields of each model are in `fields.py` and offer only the filters and sorting the server supports for
  them; the query logic is in `query.py`. Keep queries typed: `lib/aiopaperless/type_checks` must pass mypy.
  Only conditions on custom field values (`d.custom_field(...)`) have `|`, since the server evaluates them as one
  `custom_field_query`.
- Documents are changed by changing their fields and calling `save()` (`TrackedEntity` in `models.py`), which
  sends only the changed fields. In the integration, never change the documents of a coordinator in place:
  change a `copy.deepcopy()` of it, or load it with `documents.get()` first when a list (tags, custom fields)
  changes, since lists are sent whole.
- `update()` and `delete()` of a document query change all matches through the bulk edit endpoints
  (`bulk.py`). They send the IDs of the matches, never the filters of the query, and refuse a query without
  a condition unless `all_documents=True`.
- Library tests run against the local mock server in `lib/aiopaperless/tests`. Integration tests mock
  `PaperlessClient`.

## Git and GitHub

- Write everything in the repository in English: code, comments, commit messages, PR titles and
  descriptions, review comments.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/),
  for example `feat: add tag sensor` or `ci: bump ruff`.
- PR titles describe the change briefly.

## Running checks locally

CI uses Python 3.14 and the versions pinned in `requirements_test.txt`:

```shell
uv venv -p 3.14 .venv
uv pip install -p .venv -r requirements_test.txt
source .venv/bin/activate

ruff check . && ruff format --check .
mypy custom_components
MYPYPATH=custom_components/paperless_ngx mypy lib/aiopaperless/type_checks
pylint custom_components tests
PYTHONPATH=custom_components/paperless_ngx:lib/aiopaperless/tests pylint lib/aiopaperless/tests

# The 95 % coverage minimum applies to both runs combined.
pytest -c lib/aiopaperless/pyproject.toml lib/aiopaperless/tests --cov --cov-report= --cov-fail-under=0
pytest --cov --cov-append
```

- Dependabot updates `homeassistant` and `pytest-homeassistant` together in one pull request (group
  `home-assistant` in `.github/dependabot.yml`), because each `pytest-homeassistant` release requires exactly
  its own Home Assistant version.
- CI runs the tests a second time against the minimum Home Assistant version in `hacs.json`, with the
  `pytest-homeassistant` release of that version. To run them locally, install these on top of
  `requirements_test.txt`, for example for 2026.12.0:

  ```shell
  uv pip install "homeassistant==2026.12.0" "pytest-homeassistant[bluetooth]==2026.12.0"
  ```

  Raising the minimum in `hacs.json` moves the CI job along.
- Update snapshots with `pytest --snapshot-update` and review the diff.
- There is no `strings.json`: edit `translations/en.json` directly and add every new or changed text to
  `translations/de.json` as well. `tests/test_translations.py` checks that both have the same keys and
  placeholders.
- hassfest and the Marketplace validation only run in CI. The Marketplace validation is skipped while
  the repository is private.
