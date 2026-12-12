"""Bulk edits of documents and the tasks that run them on the server.

DocumentQuery.update() and delete() send the IDs of the matching documents
to the bulk edit endpoints of Paperless-ngx. Since version 3.5 the server
queues each bulk edit as a task and answers with its ID; older versions
make the change before they answer.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Final

from ._transport import Transport
from .exceptions import PaperlessError, PaperlessResponseError, PaperlessTaskError

# Seconds before the first request for the status of a task. The wait
# doubles after every request, up to the longest wait.
TASK_POLL_INTERVAL: Final = 0.25
TASK_POLL_MAX_INTERVAL: Final = 2.0

TASK_STATUS_SUCCESS: Final = "success"
# Statuses of a task that has not finished yet.
TASK_STATUSES_RUNNING: Final = frozenset({"pending", "started"})
# Statuses of a task that ended without making its change.
TASK_STATUSES_FAILED: Final = frozenset({"failure", "revoked"})


class Unset(Enum):
    """Type of UNSET, the default of arguments that change nothing."""

    UNSET = auto()


UNSET: Final = Unset.UNSET


@dataclass(frozen=True, kw_only=True, slots=True)
class BulkOperation:
    """A bulk edit request, without the documents it applies to."""

    # The method of the bulk edit, such as set_correspondent, or delete.
    name: str
    path: str
    body: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True, slots=True)
class BulkResult:
    """The result of DocumentQuery.update() or DocumentQuery.delete().

    document_ids lists the documents that matched the query, which the
    changes were sent for. task_ids lists the tasks the server queued for the
    changes, one per bulk edit. Paperless-ngx queues tasks since version 3.5;
    older versions make the changes right away, so the list stays empty.
    """

    document_ids: tuple[int, ...] = ()
    task_ids: tuple[str, ...] = ()


async def run_bulk_operations(
    transport: Transport,
    operations: Sequence[BulkOperation],
    document_ids: Sequence[int],
    *,
    wait: bool,
) -> BulkResult:
    """Send bulk edits for documents, one after the other.

    With wait, every queued task has to finish before the next bulk edit is
    sent. Bulk edits the server accepted are not undone if a later one fails.
    Notes on the error name them, and a queued task whose wait failed; the
    notes are also added if the wait is cancelled, for example by
    asyncio.timeout(), which raises TimeoutError from the CancelledError.
    """
    task_ids: list[str] = []
    done: list[str] = []
    for operation in operations:
        task_id: str | None = None
        try:
            task_id = await _send(transport, operation, document_ids)
            if task_id is not None:
                task_ids.append(task_id)
                if wait:
                    await wait_for_task(transport, task_id)
        except (PaperlessError, asyncio.CancelledError) as err:
            if task_id is not None and not isinstance(err, PaperlessTaskError):
                err.add_note(
                    f"Paperless-ngx queued {operation.name} as task {task_id}, "
                    "which may still run"
                )
            if done:
                err.add_note(
                    f"{operation.name} did not finish; earlier bulk edits the "
                    f"server accepted are not undone: {', '.join(done)}"
                )
            raise
        done.append(operation.name)
    return BulkResult(document_ids=tuple(document_ids), task_ids=tuple(task_ids))


async def _send(
    transport: Transport, operation: BulkOperation, document_ids: Sequence[int]
) -> str | None:
    """Send a bulk edit and return the ID of its task, if the server queued one."""
    response = await transport.request(
        "POST",
        operation.path,
        json_body={**operation.body, "documents": list(document_ids)},
    )
    data = response.json()
    if not isinstance(data, dict):
        msg = f"Expected a JSON object from {operation.path}, got {data!r:.100}"
        raise PaperlessResponseError(msg)
    task_id = data.get("task_id")
    if task_id is None:
        return None
    if not isinstance(task_id, str) or not task_id:
        msg = f"Expected a task ID from {operation.path}, got {task_id!r:.100}"
        raise PaperlessResponseError(msg)
    return task_id


async def wait_for_task(transport: Transport, task_id: str) -> None:
    """Wait until a task on the server has finished.

    Raises PaperlessTaskError if the task failed or was revoked.
    """
    interval = TASK_POLL_INTERVAL
    while True:
        await asyncio.sleep(interval)
        status, detail = await _task_status(transport, task_id)
        if status == TASK_STATUS_SUCCESS:
            return
        if status in TASK_STATUSES_FAILED:
            msg = f"Task {task_id} ended with status {status}"
            if detail:
                msg = f"{msg}: {detail}"
            raise PaperlessTaskError(
                msg, task_id=task_id, task_status=status, detail=detail
            )
        if status not in TASK_STATUSES_RUNNING:
            msg = f"Unexpected status {status!r:.100} of task {task_id}"
            raise PaperlessResponseError(msg)
        interval = min(interval * 2, TASK_POLL_MAX_INTERVAL)


async def _task_status(transport: Transport, task_id: str) -> tuple[str, str | None]:
    """Return the status of a task and its error message, if any."""
    data = await transport.get_json("tasks/", query={"task_id": task_id})
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        msg = f"Expected a page of tasks, got {data!r:.100}"
        raise PaperlessResponseError(msg)
    for item in results:
        if not isinstance(item, dict) or item.get("task_id") != task_id:
            continue
        status = item.get("status")
        if not isinstance(status, str):
            msg = f"Expected the status of task {task_id}, got {status!r:.100}"
            raise PaperlessResponseError(msg)
        return status, _task_error(item.get("result_data"))
    msg = f"The server does not list task {task_id}"
    raise PaperlessResponseError(msg)


def _task_error(result: object) -> str | None:
    """Return the error message of a task, or why it was revoked."""
    if not isinstance(result, dict):
        return None
    for key in ("error_message", "reason"):
        if isinstance(message := result.get(key), str) and message:
            return message
    return None
