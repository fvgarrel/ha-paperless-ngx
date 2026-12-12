"""Endpoint groups of the Paperless-ngx client, such as client.documents."""

from ._transport import Transport
from .exceptions import PaperlessResponseError


class Resource:
    """Base class of an endpoint group that shares the client's transport.

    Endpoints that return a single object, such as statistics, are methods of
    the client. Endpoints that belong to a collection, such as documents or
    tags, are grouped in a resource.
    """

    def __init__(self, transport: Transport) -> None:
        """Initialize the resource with the transport of the client."""
        self._transport = transport


class DocumentsResource(Resource):
    """Endpoints below /api/documents/."""

    async def next_asn(self) -> int:
        """Return the next free archive serial number."""
        data = await self._transport.get_json("documents/next_asn/")
        if isinstance(data, bool) or not isinstance(data, int):
            msg = f"Expected an integer for the next ASN, got {data!r}"
            raise PaperlessResponseError(msg)
        return data
