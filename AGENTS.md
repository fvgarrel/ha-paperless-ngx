# Agent instructions

Custom integration for Home Assistant. Read these first:

- [README.md](README.md): what the integration does
- [Development](README.md#development) in the README: the structure of the repository and the commands of the checks
- [lib/aiopaperless/README.md](lib/aiopaperless/README.md): the client library

This file only covers the guidelines. Details belong in the code and its docstrings. Keep this file and the READMEs
short.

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
