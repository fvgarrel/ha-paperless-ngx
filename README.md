# Paperless-ngx for Home Assistant

Custom integration for [Paperless-ngx](https://docs.paperless-ngx.com/), distributed through the Home Assistant Marketplace.
It provides sensors for document statistics and system status, a to-do list of the documents in the
inbox, and an update entity for the Paperless-ngx server version. It needs Paperless-ngx 3.0 or newer.

This repository is the continuation of the `paperless_ngx` integration that ships with Home Assistant Core.
It uses the same domain, unique IDs and config entry format, so an existing setup keeps all of its
entities when you switch to this version.

## Installation

### Marketplace

[![Open your Home Assistant instance and add this repository to the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fvgarrel&repository=ha-paperless-ngx&category=integration)

1. Select the button above to open this repository in the Marketplace of your Home Assistant instance.
   Without the button: open the Marketplace and add `fvgarrel/ha-paperless-ngx` as a custom repository
   with the category **Integration**. Custom repositories need the Marketplace to be connected to GitHub.
2. Install **Paperless-ngx**. The Marketplace asks you to confirm that it replaces the built-in
   integration with the same domain.
3. Restart Home Assistant.
4. Add the integration:

   [![Open your Home Assistant instance and start setting up Paperless-ngx.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=paperless_ngx)

   Or go to **Settings → Devices & services → Add integration** and pick **Paperless-ngx**.

### Manual

Copy `custom_components/paperless_ngx` into the `custom_components` folder of your Home Assistant
configuration and restart Home Assistant.

### Migrating from the built-in integration

Installing this custom integration overrides the built-in one, because both use the domain
`paperless_ngx`. Your existing config entry, devices and entities are picked up unchanged after the restart.

## Configuration

You need the URL of your Paperless-ngx instance and an API token. You can create a token in Paperless-ngx
under your user profile.

## Inbox to-do list

The to-do list **Inbox** has one item for every document with an inbox tag, newest first. The state of the
entity is the number of documents in the inbox. Its entity ID depends on the name of the config entry, for
example `todo.paperless_ngx_inbox`; the examples below use that ID.

- **Item:** the title of the document, or its file name if it has no title. The description shows the
  correspondent, document type, created date, tags, archive serial number and a link to the document.
- **Complete an item** to remove the document from the inbox. This removes all inbox tags from the
  document, as the Paperless-ngx web interface does. The item shows as completed and disappears with the
  refresh that follows right after.
- **Rename an item** to change the title of the document.
- The list checks for new documents every 60 seconds and after every change.

The list cannot create, delete or reorder documents, and it has no due dates. Completing and renaming
need the permission to change documents. Documents that are shared with you for viewing only are marked as
read only. Without the permission to view documents, the list is unavailable and the rest of the
integration keeps working. The labels in the descriptions are in English.

The to-do triggers, conditions and actions of Home Assistant work with the list. For example, to get a
notification for every new document in the inbox:

```yaml
triggers:
  - trigger: todo.item_added
    target:
      entity_id: todo.paperless_ngx_inbox
actions:
  - action: todo.get_items
    target:
      entity_id: todo.paperless_ngx_inbox
    response_variable: inbox
  - action: notify.notify
    data:
      title: New document in Paperless-ngx
      message: >
        {{ inbox['todo.paperless_ngx_inbox']['items']
           | selectattr('uid', 'in', trigger.item_ids)
           | map(attribute='summary') | join(', ') }}
```

`todo.item_completed` fires when an item is completed in Home Assistant, `todo.item_removed` whenever a
document leaves the inbox, also when it is processed in Paperless-ngx.

## Development

```shell
uv venv -p 3.14 .venv
uv pip install -p .venv -r requirements_test.txt
.venv/bin/pytest -c lib/aiopaperless/pyproject.toml lib/aiopaperless/tests --cov --cov-fail-under=0
.venv/bin/pytest --cov --cov-append   # fails below 95 % coverage
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy custom_components
.venv/bin/pylint custom_components tests
PYTHONPATH=custom_components/paperless_ngx:lib/aiopaperless/tests .venv/bin/pylint lib/aiopaperless/tests
```

## Continuous integration

- **Validate**: hassfest and the Marketplace repository validation, on every PR, on `main` and nightly.
- **CI**: Ruff, mypy (strict) and pylint with the configuration of Home Assistant Core, and pytest with a
  coverage minimum of 95 %.
- **Release**: publishing a GitHub release with a tag like `v0.2.0` writes that version into the
  `manifest.json` inside `paperless_ngx.zip` and attaches the zip to the release. The Marketplace
  installs this zip. In the repository, `version` in `manifest.json` stays at the placeholder `0.0.0`
  and is never bumped by hand.
