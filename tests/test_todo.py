"""Tests for the Paperless-ngx to-do platform."""

from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    SnapshotAssertion,
    async_fire_time_changed,
    patch,
    snapshot_platform,
)
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.paperless_ngx.aiopaperless import (
    CustomFieldInstance,
    Document,
    PaperlessConnectionError,
    PaperlessError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessInvalidTokenError,
    PaperlessNotFoundError,
    PaperlessResponseError,
    PaperlessValidationError,
)
from custom_components.paperless_ngx.const import CONF_DUE_DATE_FIELD_ID
from custom_components.paperless_ngx.coordinator import (
    UPDATE_INTERVAL_INBOX,
    PaperlessInboxCoordinator,
)
from homeassistant.components.todo import (
    DOMAIN as TODO_DOMAIN,
    TodoItem,
    TodoItemStatus,
    TodoListEntityFeature,
    TodoServices,
)
from homeassistant.components.todo.const import DATA_COMPONENT
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    STATE_UNAVAILABLE,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from . import setup_integration
from .conftest import DocumentServer, query_params

ENTITY_ID = "todo.paperless_ngx_inbox"

WITH_DUE_DATES = pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 1}])


@pytest.fixture(autouse=True)
def todo_only() -> Any:
    """Set up only the to-do platform."""
    with patch("custom_components.paperless_ngx.PLATFORMS", [Platform.TODO]):
        yield


async def _items(hass_ws_client: WebSocketGenerator) -> list[dict[str, Any]]:
    """Return the items of the inbox list as the frontend gets them."""
    client = await hass_ws_client()
    await client.send_json_auto_id({"type": "todo/item/list", "entity_id": ENTITY_ID})
    response = await client.receive_json()
    assert response["success"]
    return response["result"]["items"]


async def _update_item(hass: HomeAssistant, **data: Any) -> None:
    """Call the update item action of the inbox list."""
    await hass.services.async_call(
        TODO_DOMAIN,
        TodoServices.UPDATE_ITEM,
        data,
        target={ATTR_ENTITY_ID: ENTITY_ID},
        blocking=True,
    )


def _without(documents: list[Document], document_id: int) -> list[Document]:
    """Return the documents without the one with the given ID."""
    return [document for document in documents if document.id != document_id]


async def test_todo_platform(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    """The inbox list counts the documents in the inbox."""
    await setup_integration(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


async def test_todo_items(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    hass_ws_client: WebSocketGenerator,
    snapshot: SnapshotAssertion,
) -> None:
    """Every document in the inbox is an item with its metadata."""
    await setup_integration(hass, mock_config_entry)

    assert await _items(hass_ws_client) == snapshot
    mock_paperless.documents.to_list.assert_called_once_with()
    assert query_params(mock_paperless.documents) == {
        "is_in_inbox": "true",
        "ordering": ["-added", "-id"],
    }
    assert query_params(mock_paperless.correspondents) == {"id__in": (1, 7)}


async def test_todo_items_without_names(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Names the user may not see are left out of the descriptions."""
    mock_paperless.correspondents.to_list.side_effect = PaperlessForbiddenError
    mock_paperless.document_types.to_list.side_effect = PaperlessForbiddenError

    await setup_integration(hass, mock_config_entry)

    items = await _items(hass_ws_client)
    assert items[2]["description"] == (
        "[Open in Paperless-ngx](http://paperless.example.com/documents/1/details)"
    )


async def test_link_in_system_language(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The text of the link follows the system language."""
    await setup_integration(hass, mock_config_entry)

    await hass.config.async_update(language="de")
    await hass.async_block_till_done()
    # Other changes of the configuration keep the translation.
    await hass.config.async_update(location_name="Home")
    await hass.async_block_till_done()

    items = await _items(hass_ws_client)
    assert items[0]["description"] == (
        "[In Paperless-ngx öffnen](http://paperless.example.com/documents/3/details)"
    )


async def test_new_document(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    freezer: FrozenDateTimeFactory,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Documents leaving and entering the inbox update the list."""
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get(ENTITY_ID).state == "3"

    documents = mock_paperless.documents.to_list.return_value
    mock_paperless.documents.to_list.return_value = documents[1:]
    freezer.tick(UPDATE_INTERVAL_INBOX)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(ENTITY_ID).state == "2"

    new_document = replace(documents[0], id=4, title="New letter")
    mock_paperless.documents.to_list.return_value = [new_document, *documents[1:]]
    freezer.tick(UPDATE_INTERVAL_INBOX)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(ENTITY_ID).state == "3"
    assert [item["uid"] for item in await _items(hass_ws_client)] == ["4", "2", "1"]


async def test_complete_item(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    document_server: DocumentServer,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Completing an item removes the inbox tags, then the document leaves."""
    await setup_integration(hass, mock_config_entry)
    client = await hass_ws_client()
    await client.send_json_auto_id(
        {"type": "todo/item/subscribe", "entity_id": ENTITY_ID}
    )
    assert (await client.receive_json())["success"]
    initial = await client.receive_json()
    assert len(initial["event"]["items"]) == 3
    statistics_calls = mock_paperless.statistics.call_count
    documents = mock_paperless.documents.to_list.return_value
    mock_paperless.documents.to_list.return_value = _without(documents, 1)

    await _update_item(hass, item="1", status=TodoItemStatus.COMPLETED)

    # Only the flag is sent, so the listed document is copied, not loaded.
    mock_paperless.documents.get.assert_not_called()
    assert document_server.requests == [
        ("PATCH", "documents/1/", {"remove_inbox_tags": True})
    ]
    # The item shows as completed first, so the item completed trigger fires.
    completed = await client.receive_json()
    [item] = [item for item in completed["event"]["items"] if item["uid"] == "1"]
    assert item["status"] == TodoItemStatus.COMPLETED
    assert item["completed"] is not None
    # The refresh no longer lists the document.
    refreshed = await client.receive_json()
    assert [item["uid"] for item in refreshed["event"]["items"]] == ["3", "2"]
    assert hass.states.get(ENTITY_ID).state == "2"
    # The inbox sensor is refreshed as well.
    assert mock_paperless.statistics.call_count == statistics_calls + 1


async def test_complete_item_by_summary(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
) -> None:
    """An item can be completed by its summary, the file name without title."""
    await setup_integration(hass, mock_config_entry)

    await _update_item(hass, item="scan.pdf", status=TodoItemStatus.COMPLETED)

    assert document_server.requests == [
        ("PATCH", "documents/3/", {"remove_inbox_tags": True})
    ]


async def test_rename_item(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    document_server: DocumentServer,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Renaming an item changes the title of the document at once."""
    await setup_integration(hass, mock_config_entry)
    listed = mock_paperless.documents.to_list.return_value[2]

    # The refresh after a change can wait for the cooldown of an earlier one.
    with patch.object(PaperlessInboxCoordinator, "async_request_refresh"):
        await _update_item(hass, item="1", rename="Electricity 12/2026")

        assert document_server.requests == [
            ("PATCH", "documents/1/", {"title": "Electricity 12/2026"})
        ]
        # The listed document is replaced, not changed in place.
        assert listed.title == "Electricity bill December"
        assert not listed.is_changed
        [saved] = [
            document
            for document in mock_config_entry.runtime_data.inbox.data.documents
            if document.id == 1
        ]
        assert saved.title == "Electricity 12/2026"
        # Responses to changes leave it out; it is kept.
        assert saved.user_can_change is True
        [item] = [item for item in await _items(hass_ws_client) if item["uid"] == "1"]
        assert item["summary"] == "Electricity 12/2026"
        assert item["status"] == TodoItemStatus.NEEDS_ACTION
        assert hass.states.get(ENTITY_ID).state == "3"


async def test_rename_and_complete_item(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
) -> None:
    """Renaming and completing at once sends one change."""
    await setup_integration(hass, mock_config_entry)

    await _update_item(
        hass, item="1", rename="Electricity", status=TodoItemStatus.COMPLETED
    )

    assert document_server.requests == [
        ("PATCH", "documents/1/", {"title": "Electricity", "remove_inbox_tags": True})
    ]


async def test_description_change_discarded(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    document_server: DocumentServer,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The item dialog sends the description, but changes to it are discarded."""
    await setup_integration(hass, mock_config_entry)
    [item] = [item for item in await _items(hass_ws_client) if item["uid"] == "1"]

    await _update_item(hass, item="1", description="My notes")
    mock_paperless.documents.get.assert_not_called()

    await _update_item(hass, item="1", rename="Electricity", description="My notes")
    assert document_server.requests == [
        ("PATCH", "documents/1/", {"title": "Electricity"})
    ]
    [changed] = [item for item in await _items(hass_ws_client) if item["uid"] == "1"]
    assert changed["description"] == item["description"]


async def test_update_without_change(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """An update that changes nothing sends no request."""
    await setup_integration(hass, mock_config_entry)

    await _update_item(
        hass, item="1", rename="Electricity bill December", status="needs_action"
    )

    mock_paperless.documents.get.assert_not_called()


async def test_reopen_item(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    document_server: DocumentServer,
) -> None:
    """Reopening an item adds back the removed inbox tags to the current tags."""
    await setup_integration(hass, mock_config_entry)

    with patch.object(PaperlessInboxCoordinator, "async_request_refresh"):
        await _update_item(hass, item="1", status=TodoItemStatus.COMPLETED)
        assert hass.states.get(ENTITY_ID).state == "2"
        # Meanwhile, a workflow added tag 5 to the document.
        document_server.documents[1]["tags"].append(5)
        await _update_item(hass, item="1", status=TodoItemStatus.NEEDS_ACTION)

    # The tags are sent as a whole list, so the current document is loaded.
    mock_paperless.documents.get.assert_called_once_with(1)
    assert document_server.requests == [
        ("PATCH", "documents/1/", {"remove_inbox_tags": True}),
        ("PATCH", "documents/1/", {"tags": [3, 5, 1]}),
    ]
    assert hass.states.get(ENTITY_ID).state == "3"


async def test_completed_until_refresh_shows_change(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A refresh that still lists a completed document keeps it completed.

    Only for one update interval: a document that is still listed after that
    is back in the inbox.
    """
    await setup_integration(hass, mock_config_entry)

    await _update_item(hass, item="1", status=TodoItemStatus.COMPLETED)

    assert hass.states.get(ENTITY_ID).state == "2"

    freezer.tick(UPDATE_INTERVAL_INBOX)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(ENTITY_ID).state == "3"


async def test_completed_when_refresh_fails(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failed refresh keeps completed documents completed."""
    await setup_integration(hass, mock_config_entry)
    documents = mock_paperless.documents.to_list.return_value
    mock_paperless.documents.to_list.side_effect = PaperlessConnectionError

    await _update_item(hass, item="1", status=TodoItemStatus.COMPLETED)

    assert hass.states.get(ENTITY_ID).state == STATE_UNAVAILABLE

    mock_paperless.documents.to_list.side_effect = None
    mock_paperless.documents.to_list.return_value = _without(documents, 1)
    freezer.tick(UPDATE_INTERVAL_INBOX)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(ENTITY_ID).state == "2"


async def test_document_gone(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    document_server: DocumentServer,
) -> None:
    """A document deleted meanwhile raises an error and refreshes the list."""
    await setup_integration(hass, mock_config_entry)
    documents = mock_paperless.documents.to_list.return_value
    mock_paperless.documents.to_list.return_value = _without(documents, 1)
    del document_server.documents[1]

    with pytest.raises(ServiceValidationError) as err:
        await _update_item(hass, item="1", status=TodoItemStatus.COMPLETED)

    assert err.value.translation_key == "document_not_found"
    assert hass.states.get(ENTITY_ID).state == "2"


async def test_read_only_document(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """A document the user may not change is not sent to the server."""
    await setup_integration(hass, mock_config_entry)

    with pytest.raises(ServiceValidationError) as err:
        await _update_item(hass, item="2", status=TodoItemStatus.COMPLETED)

    assert err.value.translation_key == "document_read_only"
    assert err.value.translation_placeholders == {"document": "Car insurance 2027"}
    mock_paperless.documents.get.assert_not_called()


@pytest.mark.parametrize(
    ("side_effect", "expected_error", "translation_key"),
    [
        (PaperlessNotFoundError(), ServiceValidationError, "document_not_found"),
        (
            PaperlessValidationError(
                errors={"title": ["Ensure this field has no more than 128 characters."]}
            ),
            ServiceValidationError,
            "document_change_rejected",
        ),
        (PaperlessForbiddenError(), HomeAssistantError, "document_read_only"),
        (PaperlessInactiveUserError(), HomeAssistantError, "user_inactive_or_deleted"),
        (PaperlessInvalidTokenError(), HomeAssistantError, "invalid_api_key"),
        (PaperlessConnectionError(), HomeAssistantError, "cannot_connect"),
        (PaperlessResponseError(), HomeAssistantError, "unknown"),
    ],
)
async def test_update_errors(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
    side_effect: PaperlessError,
    expected_error: type[HomeAssistantError],
    translation_key: str,
) -> None:
    """Errors of the server are raised as translated errors."""
    await setup_integration(hass, mock_config_entry)
    document_server.transport.request.side_effect = side_effect

    with pytest.raises(expected_error) as err:
        await _update_item(hass, item="1", status=TodoItemStatus.COMPLETED)

    assert type(err.value) is expected_error
    assert err.value.translation_key == translation_key
    assert hass.states.get(ENTITY_ID).state == "3"


async def test_update_rejected_message(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
) -> None:
    """The field errors of a rejected change are part of the message."""
    await setup_integration(hass, mock_config_entry)
    document_server.transport.request.side_effect = PaperlessValidationError(
        errors={"title": ["Too long.", "Really."], "detail": "Nope"}
    )

    with pytest.raises(ServiceValidationError) as err:
        await _update_item(hass, item="1", rename="x" * 200)

    assert err.value.translation_placeholders == {
        "document": "Electricity bill December",
        "errors": "title: Too long. Really.; detail: Nope",
    }


async def test_update_unknown_document(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """An item that is no longer in the inbox cannot be changed."""
    await setup_integration(hass, mock_config_entry)
    entity = hass.data[DATA_COMPONENT].get_entity(ENTITY_ID)
    assert entity is not None

    with pytest.raises(ServiceValidationError) as err:
        await entity.async_update_todo_item(
            TodoItem(uid="99", summary="Gone", status=TodoItemStatus.COMPLETED)
        )

    assert err.value.translation_key == "document_not_found"


async def test_create_item_not_supported(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Documents cannot be created from the list."""
    await setup_integration(hass, mock_config_entry)

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            TODO_DOMAIN,
            TodoServices.ADD_ITEM,
            {"item": "New document"},
            target={ATTR_ENTITY_ID: ENTITY_ID},
            blocking=True,
        )


async def test_inbox_unavailable(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    freezer: FrozenDateTimeFactory,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Without the permission to view documents, the list is unavailable."""
    documents = mock_paperless.documents.to_list.return_value
    mock_paperless.documents.to_list.side_effect = PaperlessForbiddenError

    await setup_integration(hass, mock_config_entry)

    assert hass.states.get(ENTITY_ID).state == STATE_UNAVAILABLE
    assert await _items(hass_ws_client) == []

    mock_paperless.documents.to_list.side_effect = None
    mock_paperless.documents.to_list.return_value = documents
    freezer.tick(UPDATE_INTERVAL_INBOX)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(ENTITY_ID).state == "3"


async def test_no_due_dates_without_field(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Without a selected field, items have no due date and it cannot be set."""
    await setup_integration(hass, mock_config_entry)

    assert all("due" not in item for item in await _items(hass_ws_client))
    features = hass.states.get(ENTITY_ID).attributes[ATTR_SUPPORTED_FEATURES]
    assert not features & TodoListEntityFeature.SET_DUE_DATE_ON_ITEM
    with pytest.raises(ServiceValidationError) as err:
        await _update_item(hass, item="1", due_date="2026-12-31")
    assert err.value.translation_key == "update_field_not_supported"
    mock_paperless.custom_fields.to_list.assert_not_called()


@WITH_DUE_DATES
async def test_due_dates(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The values of the selected field are the due dates of the items."""
    documents = mock_paperless.documents.to_list.return_value
    # A value that is no date is ignored.
    documents[0] = replace(
        documents[0], custom_fields=[CustomFieldInstance(field=1, value="soon")]
    )

    await setup_integration(hass, mock_config_entry)

    assert [item.get("due") for item in await _items(hass_ws_client)] == [
        None,
        "2026-12-20",
        "2026-12-15",
    ]
    assert hass.states.get(ENTITY_ID).attributes[ATTR_SUPPORTED_FEATURES] == (
        TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.SET_DUE_DATE_ON_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )
    mock_paperless.custom_fields.to_list.assert_called_once_with()
    assert query_params(mock_paperless.custom_fields) == {"id": "1"}


@WITH_DUE_DATES
async def test_set_due_date(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    document_server: DocumentServer,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Setting a due date keeps the other custom fields of the document."""
    await setup_integration(hass, mock_config_entry)
    # Meanwhile, the document got another custom field in Paperless-ngx.
    amount = {"field": 2, "value": "EUR12.00"}
    document_server.documents[3]["custom_fields"] = [amount]

    with patch.object(PaperlessInboxCoordinator, "async_request_refresh"):
        await _update_item(hass, item="3", due_date="2026-12-31")

        mock_paperless.documents.get.assert_called_once_with(3)
        assert document_server.requests == [
            (
                "PATCH",
                "documents/3/",
                {"custom_fields": [amount, {"field": 1, "value": "2026-12-31"}]},
            )
        ]
        [item] = [item for item in await _items(hass_ws_client) if item["uid"] == "3"]
        assert item["due"] == "2026-12-31"


@WITH_DUE_DATES
async def test_change_due_date(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
) -> None:
    """Changing a due date replaces the value of the field."""
    await setup_integration(hass, mock_config_entry)

    await _update_item(hass, item="1", due_date="2027-01-10")

    assert document_server.requests == [
        (
            "PATCH",
            "documents/1/",
            {
                "custom_fields": [
                    {"field": 1, "value": "2027-01-10"},
                    {"field": 3, "value": None},
                ]
            },
        )
    ]


@WITH_DUE_DATES
async def test_clear_due_date(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
) -> None:
    """Clearing a due date removes the field from the document."""
    await setup_integration(hass, mock_config_entry)

    await _update_item(hass, item="1", due_date=None)

    assert document_server.requests == [
        ("PATCH", "documents/1/", {"custom_fields": [{"field": 3, "value": None}]})
    ]


@WITH_DUE_DATES
async def test_same_due_date(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """Setting the current due date sends no request."""
    await setup_integration(hass, mock_config_entry)

    await _update_item(hass, item="1", due_date="2026-12-15")

    mock_paperless.documents.get.assert_not_called()


@WITH_DUE_DATES
async def test_complete_and_set_due_date(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
) -> None:
    """Completing an item and setting its due date sends one change."""
    await setup_integration(hass, mock_config_entry)

    await _update_item(
        hass, item="3", due_date="2026-12-31", status=TodoItemStatus.COMPLETED
    )

    assert document_server.requests == [
        (
            "PATCH",
            "documents/3/",
            {
                "custom_fields": [{"field": 1, "value": "2026-12-31"}],
                "remove_inbox_tags": True,
            },
        )
    ]
    assert hass.states.get(ENTITY_ID).state == "2"


@WITH_DUE_DATES
async def test_reopen_and_set_due_date(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
) -> None:
    """Reopening an item and setting its due date sends one change."""
    await setup_integration(hass, mock_config_entry)

    with patch.object(PaperlessInboxCoordinator, "async_request_refresh"):
        await _update_item(hass, item="1", status=TodoItemStatus.COMPLETED)
        await _update_item(
            hass, item="1", status=TodoItemStatus.NEEDS_ACTION, due_date="2027-01-10"
        )

    assert document_server.requests[1] == (
        "PATCH",
        "documents/1/",
        {
            "tags": [3, 1],
            "custom_fields": [
                {"field": 1, "value": "2027-01-10"},
                {"field": 3, "value": None},
            ],
        },
    )
    assert hass.states.get(ENTITY_ID).state == "3"


@WITH_DUE_DATES
async def test_due_date_rejected_message(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    document_server: DocumentServer,
) -> None:
    """The nested errors of rejected custom fields are part of the message."""
    await setup_integration(hass, mock_config_entry)
    document_server.transport.request.side_effect = PaperlessValidationError(
        errors={
            "custom_fields": [
                {},
                {"field": ['Invalid pk "1" - object does not exist.']},
            ]
        }
    )

    with pytest.raises(ServiceValidationError) as err:
        await _update_item(hass, item="1", due_date="2027-01-10")

    assert err.value.translation_placeholders == {
        "document": "Electricity bill December",
        "errors": 'custom_fields: field: Invalid pk "1" - object does not exist.',
    }


@WITH_DUE_DATES
@pytest.mark.parametrize(
    ("side_effect", "expected_error", "translation_key"),
    [
        (PaperlessNotFoundError(), ServiceValidationError, "document_not_found"),
        (PaperlessForbiddenError(), HomeAssistantError, "document_read_only"),
        (PaperlessConnectionError(), HomeAssistantError, "cannot_connect"),
    ],
)
async def test_due_date_load_errors(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    document_server: DocumentServer,
    side_effect: PaperlessError,
    expected_error: type[HomeAssistantError],
    translation_key: str,
) -> None:
    """Errors while loading the current document are translated too."""
    await setup_integration(hass, mock_config_entry)
    mock_paperless.documents.get.side_effect = side_effect

    with pytest.raises(expected_error) as err:
        await _update_item(hass, item="1", due_date="2027-01-10")

    assert err.value.translation_key == translation_key
    assert document_server.requests == []


@WITH_DUE_DATES
async def test_due_date_of_read_only_document(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """The due date of a document the user may not change cannot be set."""
    await setup_integration(hass, mock_config_entry)

    with pytest.raises(ServiceValidationError) as err:
        await _update_item(hass, item="2", due_date="2026-12-31")

    assert err.value.translation_key == "document_read_only"
    mock_paperless.documents.get.assert_not_called()
