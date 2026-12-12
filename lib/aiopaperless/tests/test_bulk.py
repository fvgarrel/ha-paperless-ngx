"""Tests for bulk edits and deletes of the documents a query matches."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
import json
import math
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

from aiopaperless import (
    BulkResult,
    CustomField,
    CustomFieldDataType,
    DocumentQuery,
    PaperlessClient,
    PaperlessForbiddenError,
    PaperlessResponseError,
    PaperlessTaskError,
    Tag,
)
import aiopaperless.bulk
from conftest import MockPaperless, RecordedRequest, Reply
import pytest

DUE = CustomField(id=7, name="Due", data_type=CustomFieldDataType.DATE)
INBOX = Tag(id=1, name="Inbox", is_inbox_tag=True)


def _page(results: list[Any], *, next_page: str | None = None) -> dict[str, Any]:
    """Return a page of a list endpoint."""
    return {
        "count": len(results),
        "next": next_page,
        "previous": None,
        "results": results,
    }


def _task(
    task_id: str, status: str, result: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Return a task as the tasks endpoint of Paperless-ngx 3.6 sends it."""
    return {
        "id": 1,
        "task_id": task_id,
        "task_type": "bulk_update",
        "status": status,
        "result_data": result,
    }


@dataclass
class BulkServer:
    """Answers the endpoints of bulk edits like Paperless-ngx 3.6.

    matches holds the IDs of the documents that meet the filters of the
    query; the filters themselves are not evaluated. Every bulk edit queues
    a task named after its number. statuses holds the statuses the tasks
    endpoint reports for a task, one per request, repeating the last one.
    Without queue_tasks, the server answers like Paperless-ngx 3.4, which
    makes the change before it answers.
    """

    matches: list[int] = field(default_factory=lambda: [3, 1, 2])
    statuses: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    queue_tasks: bool = True
    sent: int = 0

    def install(self, paperless: MockPaperless) -> None:
        """Answer the routes of the mock server."""
        paperless.handle("/api/documents/", self.documents)
        paperless.handle("/api/documents/bulk_edit/", self.bulk, method="POST")
        paperless.handle("/api/documents/delete/", self.bulk, method="POST")
        paperless.handle("/api/tasks/", self.tasks)

    def documents(self, request: RecordedRequest) -> Reply:
        """Return a page of the IDs of the matching documents."""
        assert request.query["fields"] == "id"
        page, size = int(request.query["page"]), int(request.query["page_size"])
        chunk = self.matches[(page - 1) * size : page * size]
        next_page = "https://x/?page=next" if page * size < len(self.matches) else None
        body = _page([{"id": item} for item in chunk], next_page=next_page)
        return Reply(body=json.dumps(body).encode())

    def bulk(self, request: RecordedRequest) -> Reply:
        """Accept a bulk edit and queue a task for it."""
        self.sent += 1
        body: dict[str, Any] = {"result": "OK"}
        if self.queue_tasks:
            body["task_id"] = f"task-{self.sent}"
        return Reply(body=json.dumps(body).encode())

    def tasks(self, request: RecordedRequest) -> Reply:
        """Return the next status of a task."""
        task_id = request.query["task_id"]
        statuses = self.statuses.setdefault(task_id, [_task(task_id, "success")])
        task = statuses.pop(0) if len(statuses) > 1 else statuses[0]
        return Reply(body=json.dumps(_page([task])).encode())


@pytest.fixture
def server(paperless: MockPaperless) -> BulkServer:
    """Return the bulk edit endpoints of the mock server."""
    bulk_server = BulkServer()
    bulk_server.install(paperless)
    return bulk_server


@pytest.fixture(autouse=True)
def sleep(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Wait for tasks without sleeping; returns the mock of asyncio.sleep."""
    mock = AsyncMock()
    monkeypatch.setattr(
        aiopaperless.bulk,
        "asyncio",
        SimpleNamespace(sleep=mock, CancelledError=asyncio.CancelledError),
    )
    return mock


def _sent(paperless: MockPaperless) -> list[tuple[str, str, Any]]:
    """Return the method, path and JSON body or task ID of the requests.

    The requests for the IDs of the matching documents are left out.
    """
    return [
        (
            request.method,
            request.path,
            request.json() if request.method == "POST" else request.query["task_id"],
        )
        for request in paperless.requests
        if request.path != "/api/documents/"
    ]


def _inbox(client: PaperlessClient) -> DocumentQuery:
    """Return a query of the documents in the inbox."""
    return client.documents.where(lambda d: d.is_in_inbox)


async def test_update_waits_for_task(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    sleep: AsyncMock,
) -> None:
    """update() sends the IDs of the matches and waits for the task."""
    server.statuses["task-1"] = [
        _task("task-1", "pending"),
        _task("task-1", "started"),
        _task("task-1", "success"),
    ]

    result = await _inbox(client).update(correspondent=5)

    assert result == BulkResult(document_ids=(3, 1, 2), task_ids=("task-1",))
    ids_request = paperless.requests[0]
    assert ids_request.query == {
        "is_in_inbox": "true",
        "fields": "id",
        "page": "1",
        "page_size": "10000",
    }
    assert _sent(paperless) == [
        (
            "POST",
            "/api/documents/bulk_edit/",
            {
                "method": "set_correspondent",
                "parameters": {"correspondent": 5},
                "documents": [3, 1, 2],
            },
        ),
        ("GET", "/api/tasks/", "task-1"),
        ("GET", "/api/tasks/", "task-1"),
        ("GET", "/api/tasks/", "task-1"),
    ]
    assert [call.args[0] for call in sleep.await_args_list] == [0.25, 0.5, 1.0]


async def test_wait_doubles_up_to_limit(
    client: PaperlessClient, server: BulkServer, sleep: AsyncMock
) -> None:
    """The wait between two status requests doubles up to two seconds."""
    server.statuses["task-1"] = [_task("task-1", "pending")] * 6 + [
        _task("task-1", "success")
    ]

    await _inbox(client).update(add_tags=[4])

    assert [call.args[0] for call in sleep.await_args_list] == [
        0.25,
        0.5,
        1.0,
        2.0,
        2.0,
        2.0,
        2.0,
    ]


@pytest.mark.parametrize(
    ("changes", "method", "parameters"),
    [
        ({"correspondent": None}, "set_correspondent", {"correspondent": None}),
        (
            {"document_type": SimpleNamespace(id=4)},
            "set_document_type",
            {"document_type": 4},
        ),
        ({"storage_path": 2}, "set_storage_path", {"storage_path": 2}),
        ({"storage_path": None}, "set_storage_path", {"storage_path": None}),
        (
            {"add_tags": [INBOX, 4, 1]},
            "modify_tags",
            {"add_tags": [1, 4], "remove_tags": []},
        ),
        (
            {"remove_tags": (tag for tag in (INBOX,))},
            "modify_tags",
            {"add_tags": [], "remove_tags": [1]},
        ),
        (
            {"set_custom_fields": {DUE: date(2026, 12, 31), 8: None}},
            "modify_custom_fields",
            {
                "add_custom_fields": {"7": "2026-12-31", "8": None},
                "remove_custom_fields": [],
            },
        ),
        (
            {"set_custom_fields": {9: {"nested": [1, 2.5, True]}}},
            "modify_custom_fields",
            {
                "add_custom_fields": {"9": {"nested": [1, 2.5, True]}},
                "remove_custom_fields": [],
            },
        ),
        (
            {"remove_custom_fields": [DUE, 7]},
            "modify_custom_fields",
            {"add_custom_fields": {}, "remove_custom_fields": [7]},
        ),
    ],
)
async def test_update_operation(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    changes: dict[str, Any],
    method: str,
    parameters: dict[str, Any],
) -> None:
    """Every change becomes the matching bulk edit; IDs are not repeated."""
    await _inbox(client).update(**changes)

    assert _sent(paperless) == [
        (
            "POST",
            "/api/documents/bulk_edit/",
            {"method": method, "parameters": parameters, "documents": [3, 1, 2]},
        ),
        ("GET", "/api/tasks/", "task-1"),
    ]


async def test_update_operations_in_order(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """Several changes are sent one after the other, each after its task."""
    result = await _inbox(client).update(
        remove_custom_fields=[DUE],
        remove_tags=[INBOX],
        add_tags=[4],
        storage_path=None,
        document_type=2,
        correspondent=1,
    )

    assert result == BulkResult(
        document_ids=(3, 1, 2),
        task_ids=("task-1", "task-2", "task-3", "task-4", "task-5"),
    )
    assert [
        (method, path, body["method"] if method == "POST" else body)
        for method, path, body in _sent(paperless)
    ] == [
        ("POST", "/api/documents/bulk_edit/", "set_correspondent"),
        ("GET", "/api/tasks/", "task-1"),
        ("POST", "/api/documents/bulk_edit/", "set_document_type"),
        ("GET", "/api/tasks/", "task-2"),
        ("POST", "/api/documents/bulk_edit/", "set_storage_path"),
        ("GET", "/api/tasks/", "task-3"),
        ("POST", "/api/documents/bulk_edit/", "modify_tags"),
        ("GET", "/api/tasks/", "task-4"),
        ("POST", "/api/documents/bulk_edit/", "modify_custom_fields"),
        ("GET", "/api/tasks/", "task-5"),
    ]
    # The IDs are fetched once, before the first bulk edit.
    assert [request.path for request in paperless.requests].count(
        "/api/documents/"
    ) == 1


async def test_update_without_waiting(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    sleep: AsyncMock,
) -> None:
    """With wait=False, the tasks are queued and not awaited."""
    result = await _inbox(client).update(correspondent=1, add_tags=[2], wait=False)

    assert result == BulkResult(document_ids=(3, 1, 2), task_ids=("task-1", "task-2"))
    assert [path for _, path, _ in _sent(paperless)] == [
        "/api/documents/bulk_edit/",
        "/api/documents/bulk_edit/",
    ]
    sleep.assert_not_awaited()


async def test_update_before_tasks(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    sleep: AsyncMock,
) -> None:
    """Paperless-ngx before 3.5 makes the change before it answers."""
    server.queue_tasks = False

    result = await _inbox(client).update(correspondent=1, add_tags=[2])

    assert result == BulkResult(document_ids=(3, 1, 2))
    assert [path for _, path, _ in _sent(paperless)] == [
        "/api/documents/bulk_edit/",
        "/api/documents/bulk_edit/",
    ]
    sleep.assert_not_awaited()


async def test_delete(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """delete() moves the matches to the trash and waits for the task."""
    result = await _inbox(client).delete()

    assert result == BulkResult(document_ids=(3, 1, 2), task_ids=("task-1",))
    assert _sent(paperless) == [
        ("POST", "/api/documents/delete/", {"documents": [3, 1, 2]}),
        ("GET", "/api/tasks/", "task-1"),
    ]


async def test_delete_without_waiting(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """delete(wait=False) returns once the task is queued."""
    result = await _inbox(client).delete(wait=False)

    assert result.task_ids == ("task-1",)
    assert _sent(paperless) == [
        ("POST", "/api/documents/delete/", {"documents": [3, 1, 2]})
    ]


async def test_bulk_with_limit_and_order(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """A limit restricts the query and changes only the first documents."""
    result = await client.documents.order_by(lambda d: d.added.desc()).limit(2).delete()

    assert result.document_ids == (3, 1)
    ids_request = paperless.requests[0]
    assert ids_request.query == {
        "ordering": "-added",
        "fields": "id",
        "page": "1",
        "page_size": "2",
    }


async def test_bulk_with_search(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """A search restricts the query; its IDs come in small pages."""
    result = await client.documents.search("invoice").update(add_tags=[2])

    assert result.document_ids == (3, 1, 2)
    ids_request = paperless.requests[0]
    assert ids_request.query == {
        "text": "invoice",
        "fields": "id",
        "page": "1",
        "page_size": "100",
    }


async def test_bulk_ids_of_all_pages(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The IDs of every page of matches are sent, each once."""
    monkeypatch.setattr("aiopaperless.query.ID_PAGE_SIZE", 2)
    # A document with two matching tags is listed twice.
    server.matches = [5, 4, 4, 3, 2, 1]

    result = await client.documents.where(
        lambda d: d.tags.name.contains("bill")
    ).delete()

    assert result.document_ids == (5, 4, 3, 2, 1)
    assert _sent(paperless)[0] == (
        "POST",
        "/api/documents/delete/",
        {"documents": [5, 4, 3, 2, 1]},
    )


@pytest.mark.parametrize(
    "run",
    [
        lambda query: query.update(correspondent=1),
        lambda query: query.delete(),
    ],
)
async def test_bulk_without_condition(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    run: Callable[[DocumentQuery], Any],
) -> None:
    """A query without condition changes nothing unless all_documents is set."""
    for query in (
        client.documents.query(),
        client.documents.order_by(lambda d: d.id),
        # A condition without filters does not restrict the query either.
        client.documents.where(lambda d: d.tags.contains()),
    ):
        with pytest.raises(ValueError, match="all_documents=True"):
            await run(query)
    assert paperless.requests == []


async def test_bulk_by_custom_field_condition(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """A condition on a custom field value restricts the query."""
    result = await client.documents.where(
        lambda d: ~d.custom_field(DUE).exists()
    ).update(set_custom_fields={DUE: date(2026, 12, 31)})

    assert result.document_ids == (3, 1, 2)
    assert paperless.requests[0].query["custom_field_query"] == (
        '["NOT",[7,"exists",true]]'
    )


async def test_bulk_all_documents(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """With all_documents, every document is changed."""
    result = await client.documents.query().update(add_tags=[2], all_documents=True)
    await client.documents.query().delete(all_documents=True)

    assert result.document_ids == (3, 1, 2)
    assert paperless.requests[0].query == {
        "fields": "id",
        "page": "1",
        "page_size": "10000",
    }


@pytest.mark.parametrize(
    "query",
    [
        lambda client: client.documents.where(lambda d: d.id.is_in()),
        lambda client: client.documents.limit(0),
    ],
)
async def test_bulk_matches_nothing_by_query(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    query: Callable[[PaperlessClient], DocumentQuery],
) -> None:
    """A query that cannot match sends nothing."""
    assert await query(client).update(correspondent=1) == BulkResult()
    assert await query(client).delete() == BulkResult()
    assert paperless.requests == []


async def test_bulk_without_matches(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """Without matching documents, no bulk edit is sent."""
    server.matches = []

    assert await _inbox(client).update(correspondent=1) == BulkResult()
    assert await _inbox(client).delete() == BulkResult()
    assert _sent(paperless) == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({}, "at least one change"),
        ({"add_tags": [], "set_custom_fields": {}}, "at least one change"),
        ({"add_tags": [1, 2], "remove_tags": [INBOX]}, r"same tag: \[1\]"),
        (
            {"set_custom_fields": {DUE: None}, "remove_custom_fields": [7]},
            r"same custom field: \[7\]",
        ),
        ({"set_custom_fields": {DUE: None, 7: "x"}}, "set twice"),
    ],
)
async def test_update_invalid_changes(
    client: PaperlessClient,
    paperless: MockPaperless,
    changes: dict[str, Any],
    message: str,
) -> None:
    """Changes that are empty or contradict each other raise ValueError."""
    with pytest.raises(ValueError, match=message):
        await _inbox(client).update(**changes)
    assert paperless.requests == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"correspondent": "5"}, "Expected an ID"),
        ({"document_type": True}, "Expected an ID"),
        ({"add_tags": ["1"]}, "Expected an ID"),
        ({"remove_custom_fields": [1.0]}, "Expected an ID"),
        ({"set_custom_fields": {"7": 1}}, "Expected an ID"),
        ({"set_custom_fields": {7: datetime(2026, 1, 1)}}, "JSON value or a date"),
        ({"set_custom_fields": {7: math.nan}}, "JSON value or a date"),
        ({"set_custom_fields": {7: {1, 2}}}, "JSON value or a date"),
    ],
)
async def test_update_invalid_values(
    client: PaperlessClient,
    paperless: MockPaperless,
    changes: dict[str, Any],
    message: str,
) -> None:
    """IDs and values of the wrong type raise TypeError."""
    with pytest.raises(TypeError, match=message):
        await _inbox(client).update(**changes)
    assert paperless.requests == []


@pytest.mark.parametrize(
    ("status", "result", "error", "message"),
    [
        (
            "failure",
            {
                "error_type": "PermissionDenied",
                "error_message": "Insufficient permissions to execute bulk operation",
            },
            "Insufficient permissions to execute bulk operation",
            "Task task-1 ended with status failure: Insufficient permissions",
        ),
        (
            "revoked",
            {"reason": "Task revoked before completion."},
            "Task revoked before completion.",
            "Task task-1 ended with status revoked: Task revoked",
        ),
        (
            "failure",
            {"error_message": 5, "reason": ""},
            None,
            "Task task-1 ended with status failure$",
        ),
        ("revoked", None, None, "Task task-1 ended with status revoked$"),
    ],
)
async def test_task_fails(
    client: PaperlessClient,
    server: BulkServer,
    status: str,
    result: dict[str, Any] | None,
    error: str | None,
    message: str,
) -> None:
    """A failed or revoked task raises PaperlessTaskError."""
    server.statuses["task-1"] = [_task("task-1", status, result)]

    with pytest.raises(PaperlessTaskError, match=message) as err:
        await _inbox(client).delete()

    assert err.value.task_id == "task-1"
    assert err.value.task_status == status
    assert err.value.detail == error
    assert not getattr(err.value, "__notes__", [])


async def test_later_operation_fails(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """If a later bulk edit fails, a note names the earlier ones."""
    server.statuses["task-3"] = [_task("task-3", "failure", {"error_message": "Boom"})]

    with pytest.raises(PaperlessTaskError) as err:
        await _inbox(client).update(
            correspondent=1, document_type=2, add_tags=[3], set_custom_fields={7: 1}
        )

    assert err.value.__notes__ == [
        "modify_tags did not finish; earlier bulk edits the server accepted "
        "are not undone: set_correspondent, set_document_type"
    ]
    # Nothing is sent after the failure.
    assert server.sent == 3


async def test_bulk_edit_forbidden(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """The server rejects a bulk edit if the user may not change a match."""
    paperless.reply(
        "/api/documents/bulk_edit/",
        method="POST",
        status=403,
        body="Insufficient permissions",
        content_type="text/html",
    )

    with pytest.raises(PaperlessForbiddenError) as err:
        await _inbox(client).update(correspondent=1)

    assert not getattr(err.value, "__notes__", [])


async def test_bulk_edit_forbidden_after_first(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """A rejected later bulk edit names the ones that went through."""
    replies = iter(
        [
            Reply(body=b'{"result": "OK", "task_id": "task-1"}'),
            Reply(status=403, body=b"Insufficient permissions"),
        ]
    )
    paperless.handle(
        "/api/documents/bulk_edit/", lambda request: next(replies), method="POST"
    )

    with pytest.raises(PaperlessForbiddenError) as err:
        await _inbox(client).update(correspondent=1, add_tags=[2])

    assert err.value.__notes__ == [
        "modify_tags did not finish; earlier bulk edits the server accepted "
        "are not undone: set_correspondent"
    ]


async def test_tasks_forbidden(
    client: PaperlessClient, paperless: MockPaperless, server: BulkServer
) -> None:
    """An error while waiting says that the task was queued."""
    paperless.reply("/api/tasks/", {"detail": "Forbidden"}, status=403)

    with pytest.raises(PaperlessForbiddenError) as err:
        await _inbox(client).delete()

    assert err.value.__notes__ == [
        "Paperless-ngx queued delete as task task-1, which may still run"
    ]


@pytest.mark.parametrize(
    ("bulk_reply", "message"),
    [
        (["OK"], "Expected a JSON object from documents/bulk_edit/"),
        ({"result": "OK", "task_id": 5}, "Expected a task ID"),
        ({"result": "OK", "task_id": ""}, "Expected a task ID"),
    ],
)
async def test_bulk_edit_unexpected_reply(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    bulk_reply: Any,
    message: str,
) -> None:
    """An unexpected answer to a bulk edit raises PaperlessResponseError."""
    paperless.reply("/api/documents/bulk_edit/", bulk_reply, method="POST")

    with pytest.raises(PaperlessResponseError, match=message):
        await _inbox(client).update(correspondent=1)


@pytest.mark.parametrize(
    ("tasks_reply", "message"),
    [
        ([], "Expected a page of tasks"),
        ({"results": None}, "Expected a page of tasks"),
        (_page([]), "does not list task task-1"),
        (_page(["task-1", _task("other", "success")]), "does not list task task-1"),
        (_page([{"task_id": "task-1", "status": None}]), "Expected the status"),
        (_page([_task("task-1", "SUCCESS")]), "Unexpected status 'SUCCESS'"),
    ],
)
async def test_tasks_unexpected_reply(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    tasks_reply: Any,
    message: str,
) -> None:
    """An unexpected answer about the task raises PaperlessResponseError."""
    paperless.reply("/api/tasks/", tasks_reply)

    with pytest.raises(PaperlessResponseError, match=message) as err:
        await _inbox(client).update(correspondent=1)

    assert err.value.__notes__ == [
        "Paperless-ngx queued set_correspondent as task task-1, which may still run"
    ]


async def test_wait_cancelled(
    client: PaperlessClient, server: BulkServer, sleep: AsyncMock
) -> None:
    """A timeout while waiting keeps the notes on the cancellation."""

    async def sleep_once(delay: float) -> None:
        """Return the first time, then wait until cancelled."""
        if sleep.await_count > 1:
            await asyncio.Event().wait()

    sleep.side_effect = sleep_once

    with pytest.raises(TimeoutError) as err:
        async with asyncio.timeout(0.2):
            await _inbox(client).update(correspondent=1, add_tags=[2])

    cancelled = err.value.__cause__
    assert isinstance(cancelled, asyncio.CancelledError)
    assert cancelled.__notes__ == [
        "Paperless-ngx queued modify_tags as task task-2, which may still run",
        "modify_tags did not finish; earlier bulk edits the server accepted "
        "are not undone: set_correspondent",
    ]


async def test_client_wait_for_task(
    client: PaperlessClient,
    paperless: MockPaperless,
    server: BulkServer,
    sleep: AsyncMock,
) -> None:
    """The client waits for tasks queued with wait=False."""
    server.statuses["abc"] = [_task("abc", "pending"), _task("abc", "success")]
    server.statuses["def"] = [_task("def", "failure", {"error_message": "Boom"})]

    await client.wait_for_task("abc")
    with pytest.raises(PaperlessTaskError, match="Boom"):
        await client.wait_for_task("def")

    assert _sent(paperless) == [
        ("GET", "/api/tasks/", "abc"),
        ("GET", "/api/tasks/", "abc"),
        ("GET", "/api/tasks/", "def"),
    ]
    assert sleep.await_count == 3
