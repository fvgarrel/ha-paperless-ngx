"""To-do platform for Paperless-ngx: the documents in the inbox."""

from collections.abc import Coroutine, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
import re
from typing import Any, override

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .aiopaperless import (
    Document,
    PaperlessAuthenticationError,
    PaperlessConnectionError,
    PaperlessError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessNotFoundError,
    PaperlessValidationError,
)
from .const import DOMAIN
from .coordinator import (
    UPDATE_INTERVAL_INBOX,
    InboxData,
    PaperlessConfigEntry,
    PaperlessInboxCoordinator,
    PaperlessStatisticCoordinator,
)
from .entity import PaperlessEntity

# Changes run one after another, so two changes of one document cannot
# overtake each other.
PARALLEL_UPDATES = 1

INBOX_DESCRIPTION = EntityDescription(key="inbox", translation_key="inbox")

LINK_TEXT_KEY = f"component.{DOMAIN}.common.open_document"
LINK_TEXT_DEFAULT = "Open document in Paperless-ngx"

_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]<>#|~])")


@dataclass(frozen=True, kw_only=True)
class _Completion:
    """A document completed in Home Assistant that a refresh may still list."""

    time: datetime
    removed_tags: frozenset[int]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PaperlessConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Paperless-ngx inbox to-do list."""
    async_add_entities(
        [
            PaperlessInboxTodoListEntity(
                entry.runtime_data.inbox, entry.runtime_data.statistics
            )
        ]
    )


def _escape(text: str) -> str:
    """Escape text for Markdown, so names cannot change the formatting."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", text)


def _name(names: Mapping[int, str], object_id: int | None) -> str | None:
    """Return the escaped name of an object, or None if it is unknown."""
    if object_id is None or (name := names.get(object_id)) is None:
        return None
    return _escape(name)


def _format_errors(errors: Mapping[str, Any]) -> str:
    """Return the errors by field of a rejected change as one line."""
    parts: list[str] = []
    for field, messages in errors.items():
        text = (
            messages if not isinstance(messages, list) else " ".join(map(str, messages))
        )
        parts.append(f"{field}: {text}")
    return "; ".join(parts)


class PaperlessInboxTodoListEntity(
    PaperlessEntity[PaperlessInboxCoordinator], TodoListEntity
):
    """A to-do list with one item per document in the inbox.

    Completing an item removes all inbox tags from the document. The item
    shows as completed until the next refresh, which no longer lists the
    document.
    """

    _attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM

    def __init__(
        self,
        coordinator: PaperlessInboxCoordinator,
        statistics: PaperlessStatisticCoordinator,
    ) -> None:
        """Initialize the inbox to-do list."""
        super().__init__(coordinator, INBOX_DESCRIPTION)
        self._statistics = statistics
        self._completed: dict[int, _Completion] = {}
        self._language: str | None = None
        self._link_text = LINK_TEXT_DEFAULT

    @override
    async def async_added_to_hass(self) -> None:
        """Translate the link in the descriptions into the system language."""
        await super().async_added_to_hass()
        await self._async_translate_link()
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_CORE_CONFIG_UPDATE, self._async_core_config_updated
            )
        )

    async def _async_core_config_updated(self, event: Event) -> None:
        """Translate the link again when the system language changes."""
        if self.hass.config.language != self._language:
            await self._async_translate_link()
            self.async_write_ha_state()

    async def _async_translate_link(self) -> None:
        """Load the text of the link in the system language."""
        self._language = self.hass.config.language
        translations = await async_get_translations(
            self.hass, self._language, "common", {DOMAIN}
        )
        self._link_text = translations.get(LINK_TEXT_KEY, LINK_TEXT_DEFAULT)

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Forget completed documents that a refresh no longer lists.

        A refresh that started before a document was completed can still
        list it, so a listed document stays completed for one update
        interval. After that, it is back in the inbox.
        """
        if self.coordinator.last_update_success:
            listed = {document.id for document in self.coordinator.data.documents}
            cutoff = dt_util.now() - UPDATE_INTERVAL_INBOX
            self._completed = {
                document_id: completion
                for document_id, completion in self._completed.items()
                if document_id in listed and completion.time > cutoff
            }
        super()._handle_coordinator_update()

    @property
    @override
    def todo_items(self) -> list[TodoItem] | None:
        """Return one item per document in the inbox, newest first."""
        # The first refresh can fail, e.g. without the permission to view documents.
        if (data := self.coordinator.data_or_none) is None:
            return None
        return [self._item(document, data) for document in data.documents]

    def _item(self, document: Document, data: InboxData) -> TodoItem:
        """Return the to-do item of a document."""
        completion = self._completed.get(document.id)
        return TodoItem(
            uid=str(document.id),
            summary=self._summary(document),
            status=(
                TodoItemStatus.NEEDS_ACTION
                if completion is None
                else TodoItemStatus.COMPLETED
            ),
            completed=None if completion is None else completion.time,
            description=self._description(document, data),
        )

    @staticmethod
    def _summary(document: Document) -> str:
        """Return the title of a document, or its file name if it has none."""
        return (
            document.title or document.original_file_name or f"Document {document.id}"
        )

    def _description(self, document: Document, data: InboxData) -> str:
        """Return the correspondent and type of a document and a link to it.

        The to-do card cuts a description after three lines, so it is kept
        short: one line with the names, without labels, and one with the link.
        """
        lines: list[str] = []
        if names := [
            name
            for name in (
                _name(data.correspondent_names, document.correspondent),
                _name(data.document_type_names, document.document_type),
            )
            if name
        ]:
            lines.append(" · ".join(names))
        url = (
            self.coordinator.api.server_url / "documents" / str(document.id) / "details"
        )
        link = f"[{_escape(self._link_text)}]({url})"
        lines.append(link if document.user_can_change is not False else f"🔒 {link}")
        # Two spaces before a line break keep the lines apart in Markdown.
        return "  \n".join(lines)

    def _document(self, uid: str | None) -> Document:
        """Return the document of an item, or raise if it is not in the inbox."""
        if (data := self.coordinator.data_or_none) is not None:
            for document in data.documents:
                if str(document.id) == uid:
                    return document
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="document_not_found",
            translation_placeholders={"document": str(uid)},
        )

    @override
    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Rename a document, or remove it from the inbox or put it back."""
        document = self._document(item.uid)
        title = (
            item.summary
            if item.summary and item.summary != self._summary(document)
            else None
        )
        completion = self._completed.get(document.id)
        complete = item.status == TodoItemStatus.COMPLETED and completion is None
        reopen = item.status == TodoItemStatus.NEEDS_ACTION and completion is not None
        if title is None and not complete and not reopen:
            return
        if document.user_can_change is False:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="document_read_only",
                translation_placeholders={"document": self._summary(document)},
            )

        documents = self.coordinator.api.documents
        if completion is not None and reopen:
            # Keep tags that changed since the document was completed and
            # add back the inbox tags that completing removed.
            current = await self._async_request(document, documents.get(document.id))
            tags = [*current.tags, *(completion.removed_tags - set(current.tags))]
            changed = await self._async_request(
                document, documents.update(document.id, title=title, tags=tags)
            )
            del self._completed[document.id]
        else:
            changed = await self._async_request(
                document,
                documents.update(document.id, title=title, remove_inbox_tags=complete),
            )
            if complete:
                self._completed[document.id] = _Completion(
                    time=dt_util.now(),
                    removed_tags=frozenset(document.tags) - frozenset(changed.tags),
                )

        # Show the change at once: a refresh can be delayed by the cooldown
        # of an earlier one. Responses to changes do not say whether the user
        # may change the document, so that is kept.
        self._replace_document(
            replace(changed, user_can_change=document.user_can_change)
        )
        await self.coordinator.async_request_refresh()
        await self._statistics.async_request_refresh()

    def _replace_document(self, changed: Document) -> None:
        """Replace a document in the data of the coordinator."""
        data = self.coordinator.data
        self.coordinator.async_set_updated_data(
            replace(
                data,
                documents=[
                    changed if document.id == changed.id else document
                    for document in data.documents
                ],
            )
        )

    async def _async_request[ResultT](
        self, document: Document, request: Coroutine[Any, Any, ResultT]
    ) -> ResultT:
        """Await a request about a document and translate its errors."""
        try:
            return await request
        except PaperlessNotFoundError as err:
            await self.coordinator.async_request_refresh()
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="document_not_found",
                translation_placeholders={"document": self._summary(document)},
            ) from err
        except PaperlessValidationError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="document_change_rejected",
                translation_placeholders={
                    "document": self._summary(document),
                    "errors": _format_errors(err.errors),
                },
            ) from err
        except PaperlessForbiddenError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="document_read_only",
                translation_placeholders={"document": self._summary(document)},
            ) from err
        except PaperlessInactiveUserError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="user_inactive_or_deleted",
            ) from err
        except PaperlessAuthenticationError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="invalid_api_key",
            ) from err
        except PaperlessConnectionError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
            ) from err
        except PaperlessError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="unknown",
            ) from err
