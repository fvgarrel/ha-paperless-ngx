# Paperless-ngx for Home Assistant

Custom integration for [Paperless-ngx](https://docs.paperless-ngx.com/), distributed through HACS.
It provides sensors for document statistics and system status, plus an update entity for the
Paperless-ngx server version.

This repository is the continuation of the `paperless_ngx` integration that ships with Home Assistant Core.
It uses the same domain, unique IDs and config entry format, so an existing setup keeps all of its
entities when you switch to this version.

## Installation

### HACS

1. Open HACS in Home Assistant.
2. Search for **Paperless-ngx** and install it.
3. Restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration** and pick **Paperless-ngx**.

### Manual

Copy `custom_components/paperless_ngx` into the `custom_components` folder of your Home Assistant
configuration and restart Home Assistant.

### Migrating from the built-in integration

Installing this custom integration overrides the built-in one, because both use the domain
`paperless_ngx`. Your existing config entry, devices and entities are picked up unchanged after the restart.

## Configuration

You need the URL of your Paperless-ngx instance and an API token. You can create a token in Paperless-ngx
under your user profile.

## Development

```shell
uv venv -p 3.14 .venv
uv pip install -p .venv -r requirements_test.txt
.venv/bin/pytest --cov   # fails below 95 % coverage
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy custom_components
```

## Continuous integration

- **Validate**: hassfest and the HACS action, on every PR, on `main` and nightly.
- **CI**: Ruff, mypy (strict, as in Core) and pytest with a coverage minimum of 95 %.
- **Release**: publishing a GitHub release with a tag like `v0.2.0` writes that version into
  `manifest.json` and attaches `paperless_ngx.zip`, which HACS installs.
