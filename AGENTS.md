# Agent instructions

Custom integration `paperless_ngx` for Home Assistant, distributed through the Home Assistant Marketplace
(HACS repository format). It continues the `paperless_ngx` integration of Home Assistant Core under the same
domain, and ships its own client for the Paperless-ngx REST API, `aiopaperless`.

This file only covers the rough structure and the guidelines. Details belong in the code and its docstrings.
Keep this file and the READMEs short.

## Structure

- `custom_components/paperless_ngx/`: the integration
- `custom_components/paperless_ngx/aiopaperless/`: the client library, inside the integration so the release zip
  ships it
- `lib/aiopaperless/`: packaging, README, tests and type checks of the client library
- `tests/`: tests of the integration
- `.github/workflows/`: CI, validation and release

## Home Assistant standards

Always follow the Home Assistant developer documentation, guidelines and Integration Quality Scale:

- Integrations: https://contributors.home-assistant.io/core/integrations/
- Quality Scale: https://contributors.home-assistant.io/core/quality-scale/
- Tests: https://contributors.home-assistant.io/core/development/tests/

The integration is on the Platinum tier. Update `quality_scale.yaml` when a change affects a rule.

If something in this repository is outdated compared with the current documentation (new features,
APIs, dependencies or recommended patterns), propose the change, but do not make it unless asked.

## Integration

- Keep the domain `paperless_ngx`. Users switch from the Core integration to this one and must keep their entities.
- Keep unique IDs, translation keys, device identifiers and the config entry format stable. A change to the
  config entry data needs a new entry version and a migration.
- Support Paperless-ngx 3.0 (API version 10) or newer. Do not add code for older versions.
- There is no `strings.json`: edit `translations/en.json` and `translations/de.json` together.
- Never change the documents of a coordinator in place. Change a copy, or load the document again first when a
  list (tags, custom fields) changes, since lists are sent whole.
- `version` in `manifest.json` stays at `0.0.0`. The release workflow sets it from the tag.

## Client library

- It is our own implementation. Do not look at, copy or adapt code from other Paperless-ngx client libraries.
  Work from the official Paperless-ngx API documentation and the Paperless-ngx server source.
- No Home Assistant imports, so the library can be published on PyPI later.
- Every request goes through `_transport.py`.
- Queries stay typed and offer only the filters and sorting that the server supports.
- Bulk changes send the IDs of the matching documents, never the filters of the query.
- Library tests run against the local mock server in `lib/aiopaperless/tests`. Integration tests mock
  `PaperlessClient`.

## Git and GitHub

- Write everything in the repository in English: code, comments, commit messages, PR titles and
  descriptions, review comments.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/),
  for example `feat: add tag sensor` or `ci: bump ruff`.
- PR titles describe the change briefly.

## Checks

CI uses Python 3.14 and the versions pinned in `requirements_test.txt`, and runs the tests a second time with the
minimum Home Assistant version in `hacs.json`. hassfest and the Marketplace validation only run in CI.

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

Update snapshots with `pytest --snapshot-update` and review the diff.
