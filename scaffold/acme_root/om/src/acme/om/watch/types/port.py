"""A workspace's port: the one port a session's kind declares its workspace
serves, the short-lived, scoped handle a viewer reaches it with, and what a
host is asked to carry for one viewer's request. The handle is a grant
signed for its own purpose, as a live read's is; the gateway relays a
request that holds a live one over connections the host opens, and the
host passes it to that port of that workspace alone."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import Field

from acme.om.base import OmBase

MIN_PORT = 1
MAX_PORT = 65535
"""The ports a server takes."""


class PortGrant(OmBase):
    """What a port's handle grants once its signature verifies: one port of
    one session's workspace, reached by one viewer, until a time. It names
    the session's tenant too, so the gateway reads the session under it
    with no lookup across tenants."""

    org_id: UUID
    agent_session_id: UUID
    port: int = Field(ge=MIN_PORT, le=MAX_PORT)
    viewer_id: UUID
    expires_at: datetime


class PortRead(OmBase):
    """A handle to the port the session's kind declares, until `expires_at`,
    and the address it is reached at: `url` names the session's own origin
    and carries the handle, which the gateway trades for a cookie on that
    origin at the first request."""

    agent_session_id: UUID
    port: int = Field(ge=MIN_PORT, le=MAX_PORT)
    handle: str
    url: str
    expires_at: datetime


class RelayMode(StrEnum):
    """What a relayed request is: one HTTP exchange, or a WebSocket."""

    HTTP = "http"
    WEBSOCKET = "websocket"


class RelayAsk(OmBase):
    """What the gateway asks of the host that holds a session's workspace for
    one viewer's request: the relay to fetch and answer, the session whose
    workspace serves it, and the port. A host carries it only until
    `expires_at`, the handle's own expiry: a connection lasts no longer
    than the handle that opened it."""

    relay_id: UUID
    agent_session_id: UUID
    port: int = Field(ge=MIN_PORT, le=MAX_PORT)
    mode: RelayMode
    expires_at: datetime


class PortAdmission(OmBase):
    """A request the gateway admits to a workspace's port: the grant its
    handle carries, and the host that holds the session's workspace."""

    grant: PortGrant
    host_id: UUID
