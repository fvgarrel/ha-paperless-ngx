# Paperless-ngx for Home Assistant

Custom integration for [Paperless-ngx](https://docs.paperless-ngx.com/), the document management system, distributed
through the Home Assistant Marketplace. It lets you monitor your Paperless-ngx instance and work through its inbox.

It continues the `paperless_ngx` integration that ships with Home Assistant Core. It uses the same domain, so it
replaces the built-in integration, and an existing setup keeps all of its entities.

## Use cases

- Work through the documents in your inbox as a to-do list, with due dates, so no bill is forgotten.
- Show the number of documents and the system status on a dashboard.
- Get notified when a new document arrives, when a part of Paperless-ngx fails or when a new release is out.

## Prerequisites

1. You need Paperless-ngx 3.0 or newer. Older versions are not supported.
2. The user whose token you use needs these permissions in Paperless-ngx. Without one, the entities that need it are
   unavailable or incomplete.

   | Permission | Needed for |
   | --- | --- |
   | View documents, tags, correspondents and document types | Statistics and the inbox |
   | Change documents | Completing and changing items of the to-do list |
   | View custom fields | Selecting the field for due dates |
   | View **Admin** | Storage, status and update entities |

3. In Paperless-ngx, open **My Profile** in the user menu, create an **API Auth Token** with the circular arrow button
   and copy it. This replaces an existing token of the user.

## Installation

[![Open your Home Assistant instance and add this repository to the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fvgarrel&repository=ha-paperless-ngx&category=integration)

1. Select the button above, or add `fvgarrel/ha-paperless-ngx` with the category **Integration** as a custom
   repository in the Marketplace. Custom repositories need the Marketplace to be connected to GitHub.
2. Install **Paperless-ngx**, confirm that it replaces the built-in integration, and restart Home Assistant.

To install it manually instead, copy `custom_components/paperless_ngx` into the `custom_components` folder of your
configuration and restart Home Assistant.

If you used the built-in integration, you are done: your entry, devices and entities stay as they are.

## Configuration

[![Open your Home Assistant instance and start setting up Paperless-ngx.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=paperless_ngx)

Select the button above, or go to **Settings → Devices & services → Add integration** and pick **Paperless-ngx**.

| Field | Description |
| --- | --- |
| Host or URL | Host name or IP address, such as `paperless.local:8000`, or the URL, such as `https://paperless.example.com`. Without `http://` or `https://`, HTTPS is tried first, then HTTP. |
| API key | The API token from the [prerequisites](#prerequisites) |
| Verify SSL certificate | Turn it off for a self-signed certificate. |

To change these later, open the entry and select **Reconfigure**.

### Options

Open the entry and select **Configure** to change the options.

| Option | Description |
| --- | --- |
| Due date field | A custom field of type date in Paperless-ngx that holds the due dates of the documents in the to-do list. Changing a due date in the list changes the field. By default, no field is selected. |

## Supported functionality

### Sensors

| Sensor | Description |
| --- | --- |
| Total documents, Documents in inbox | Number of documents |
| Total characters, Tags, Correspondents, Document types | Number of each in Paperless-ngx, disabled by default |
| Next archive serial number | The next free number, disabled by default |
| Total storage, Available storage | Storage of the Paperless-ngx server |
| Status database, Status Redis | State of the database and of Redis, which queues the background tasks |
| Status sanity | Result of the last check for missing or damaged files |
| Status index, Status classifier, Status Celery | State of the search index, the automatic matching and the background tasks, disabled by default |

The status sensors are `ok`, `warning` or `error`.

### Other entities

| Entity | Description |
| --- | --- |
| Inbox (to-do list) | The documents in the inbox, with a link to each. Completing an item removes the inbox tags from the document. You can also rename documents and change their due dates. |
| Software (update) | Shows a new release of Paperless-ngx |

The integration has no actions or events of its own. In automations, use the
[to-do list actions](https://www.home-assistant.io/integrations/todo/) `todo.get_items` and `todo.update_item` to read,
complete, rename or reschedule the documents in the inbox.

## Examples

Change the entity IDs to yours.

### Get notified about new documents in the inbox

```yaml
triggers:
  - trigger: state
    entity_id: sensor.paperless_ngx_documents_in_inbox
    not_from: [unavailable, unknown]
    not_to: [unavailable, unknown]
conditions: "{{ trigger.to_state.state | int > trigger.from_state.state | int }}"
actions:
  - action: notify.notify
    data:
      title: Paperless-ngx
      message: "A new document arrived, {{ trigger.to_state.state }} are in the inbox"
```

### Get notified when a part of Paperless-ngx fails

```yaml
triggers:
  - trigger: state
    entity_id:
      - sensor.paperless_ngx_status_database
      - sensor.paperless_ngx_status_redis
      - sensor.paperless_ngx_status_sanity
    to: error
actions:
  - action: notify.notify
    data:
      title: Paperless-ngx
      message: "{{ trigger.to_state.name }} reports an error"
```

### Get the titles of the documents in the inbox every Saturday

```yaml
triggers:
  - trigger: time
    at: "10:00:00"
    weekday: sat
actions:
  - action: todo.get_items
    target:
      entity_id: todo.paperless_ngx_inbox
    data:
      status: needs_action
    response_variable: inbox
  - action: notify.notify
    data:
      title: Documents in the inbox
      message: "{{ inbox['todo.paperless_ngx_inbox']['items'] | map(attribute='summary') | join(', ') }}"
```

## Data updates

The integration polls Paperless-ngx: the inbox and the next archive serial number every minute, the statistics every
2 minutes, the system status every 5 minutes and the newest release once a day.

## Known limitations

- The to-do list cannot add or delete documents, and changes to the description of an item are discarded.
- The entities only show what the user of the API token may see.
- The update entity cannot install a release.

## Troubleshooting

| Problem | Solution |
| --- | --- |
| Invalid hostname or IP address | Check that the address with the port opens in a browser. For a self-signed certificate, turn off **Verify SSL certificate**. |
| Invalid API key | Create a new token, see the [prerequisites](#prerequisites). |
| The token does not have permission to access the API | Check the [permissions](#prerequisites) of the user. To test the token, open `/api/schema/view/` on your Paperless-ngx server, select **Authorize**, enter the token under **tokenAuth** and run `/api/statistics/`. If that works, check whether a reverse proxy answers with HTTP 403. |
| The user is inactive or has been deleted | Activate the user in Paperless-ngx, or use the token of another user. |
| Storage, status and update entities are unavailable | Give the user the permission to view **Admin**, then reload the entry. |
| Paperless-ngx 3.0 or newer is required | Update Paperless-ngx, then reload the entry. |
| Due date field not found | Select another field in the [options](#options). |

For anything else, enable debug logging on the entry, reproduce the problem and open an
[issue](https://github.com/fvgarrel/ha-paperless-ngx/issues) with the log and the diagnostics.

## Removing the integration

1. Go to **Settings → Devices & services → Paperless-ngx**, open the menu (⋮) of the entry and select **Delete**.
2. Remove **Paperless-ngx** in the Marketplace, or delete `custom_components/paperless_ngx` for a manual
   installation, and restart Home Assistant. The built-in integration is then available again.
3. The API token stays valid in Paperless-ngx. If nothing else uses it, create a new one under **My Profile**, which
   replaces it, or delete it in the Django admin.

## Development

### Structure

| Path | Content |
| --- | --- |
| `custom_components/paperless_ngx/` | The integration |
| `custom_components/paperless_ngx/aiopaperless/` | The client library for the Paperless-ngx API, inside the integration so the release zip ships it |
| `custom_components/paperless_ngx/translations/` | Texts in English and German |
| `custom_components/paperless_ngx/brand/` | Icons and logos |
| `custom_components/paperless_ngx/quality_scale.yaml` | State of the rules of the Integration Quality Scale |
| `lib/aiopaperless/` | Packaging, [README](lib/aiopaperless/README.md), tests and type checks of the client library |
| `tests/` | Tests of the integration, with fixtures and snapshots |
| `.github/workflows/ci.yml` | Ruff, mypy, pylint and pytest |
| `.github/workflows/validate.yml` | hassfest and the Marketplace validation |
| `.github/workflows/release.yml` | Attaches the zip for the Marketplace to a release, with the version from its tag |
| `.github/dependabot.yml` | Updates of the dependencies and GitHub actions |
| `hacs.json` | Metadata for the Marketplace, such as the minimum Home Assistant version |
| `pyproject.toml` | Settings of Ruff, mypy, pylint, pytest and coverage |
| `requirements_test.txt` | Pinned versions of Home Assistant and the tools for the checks |
| `AGENTS.md` | Guidelines for AI agents |

### Checks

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
