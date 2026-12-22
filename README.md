# Paperless-ngx for Home Assistant

Custom integration for [Paperless-ngx](https://docs.paperless-ngx.com/), the document management system, distributed
through the Home Assistant Marketplace. It needs Paperless-ngx 3.0 or newer.

Use it, for example, to:

- work through the documents in your inbox as a to-do list, with due dates,
- show the number of documents and the system status on a dashboard,
- get notified when documents wait in the inbox or about a new release of Paperless-ngx.

It continues the `paperless_ngx` integration that ships with Home Assistant Core. It uses the same domain, so it
replaces the built-in integration, and an existing setup keeps all of its entities.

## Installation

[![Open your Home Assistant instance and add this repository to the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fvgarrel&repository=ha-paperless-ngx&category=integration)

1. Select the button above, or add `fvgarrel/ha-paperless-ngx` with the category **Integration** as a custom
   repository in the Marketplace. Custom repositories need the Marketplace to be connected to GitHub.
2. Install **Paperless-ngx**, confirm that it replaces the built-in integration, and restart Home Assistant.
3. Add the integration:

   [![Open your Home Assistant instance and start setting up Paperless-ngx.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=paperless_ngx)

   Or go to **Settings → Devices & services → Add integration** and pick **Paperless-ngx**.

To install it manually, copy `custom_components/paperless_ngx` into the `custom_components` folder of your
configuration instead of steps 1 and 2, and restart Home Assistant.

To switch from the built-in integration, skip step 3. Your entry, devices and entities stay as they are.

## Configuration

| Field | Description |
| --- | --- |
| Host or URL | Host name or IP address, such as `paperless.local:8000`, or the URL, such as `https://paperless.example.com`. Without `http://` or `https://`, HTTPS is tried first, then HTTP. |
| API key | An API token, which you create in Paperless-ngx in your user profile |
| Verify SSL certificate | Turn it off for a self-signed certificate. |

To change these later, open the entry under **Settings → Devices & services → Paperless-ngx** and select
**Reconfigure**.

Select **Configure** there to set the **Due date field**, a custom field of type date in Paperless-ngx. Its values
are the due dates of the documents in the inbox to-do list. By default, no field is selected.

## Entities

| Entity | Description |
| --- | --- |
| Inbox (to-do list) | The documents in the inbox. Completing an item removes the inbox tags from the document. You can also rename documents and change their due dates. |
| Total documents, Documents in inbox (sensors) | Number of documents |
| Total characters, Tags, Correspondents, Document types (sensors) | More statistics, disabled by default |
| Next archive serial number (sensor) | The next free number, disabled by default |
| Total storage, Available storage (sensors) | Storage of the Paperless-ngx server |
| Status database, Status Redis (sensors) | State of the database and of Redis, which queues the background tasks |
| Status sanity (sensor) | Result of the last check for missing or damaged files |
| Status index, Status classifier, Status Celery (sensors) | State of the search index, the automatic matching and the background tasks, disabled by default |
| Software (update) | Shows a new release of Paperless-ngx |

The status sensors are `ok`, `warning` or `error`.

## Examples

Change the entity IDs to yours.

Send a notification when the inbox is no longer empty:

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.paperless_ngx_documents_in_inbox
    above: 0
actions:
  - action: notify.notify
    data:
      title: Paperless-ngx
      message: "{{ trigger.to_state.state }} documents are waiting in the inbox"
```

Send a notification when a part of Paperless-ngx has a problem:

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

Send the titles of the documents in the inbox every Saturday:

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
- The entities only show what the user of the API token may see. The storage and status sensors and the update entity
  need the permission to view the system status.
- The update entity cannot install a release.

## Troubleshooting

| Problem | Solution |
| --- | --- |
| Invalid hostname or IP address | Check the address and port in a browser. For a self-signed certificate, turn off **Verify SSL certificate**. |
| Invalid API key | Create a new token in your user profile in Paperless-ngx. |
| The token does not have permission to access the API | Give the user of the token the missing permission in Paperless-ngx. |
| Paperless-ngx 3.0 or newer is required | Update Paperless-ngx, then reload the entry. |
| Due date field not found | Select another field in the options of the entry. |

For anything else, enable debug logging on the entry, reproduce the problem and open an
[issue](https://github.com/fvgarrel/ha-paperless-ngx/issues) with the log and the diagnostics.

## Removal

1. Go to **Settings → Devices & services → Paperless-ngx**, open the menu (⋮) of the entry and select **Delete**.
2. Remove **Paperless-ngx** in the Marketplace, or delete `custom_components/paperless_ngx` for a manual
   installation, and restart Home Assistant. The built-in integration is then available again.
3. The API token stays valid in Paperless-ngx. If nothing else uses it, create a new one under **My Profile**, which
   replaces it, or delete it in the Django admin.

## Development

The integration ships its own client for the Paperless-ngx API, [`aiopaperless`](lib/aiopaperless/README.md).
Guidelines and the commands to run the checks are in [AGENTS.md](AGENTS.md).
