"""The relay of a viewer's request to a workspace's port, between the
gateway's process the viewer reached and the one the host's calls reach,
which may be another: the ask the host's control stream carries, and the
two legs of frames, one toward the host and one back. Every part sits on
the shared cache, so any process of the gateway serves either end, and
a wake on the topic bus moves each reader at once. A relay is a cache of
one request: a part lost, or a side gone quiet past its deadline, ends
the request, and the viewer asks again."""

from abc import ABC, abstractmethod
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from acme.om.context import stageless
from acme.om.watch.types.port import RelayAsk

ASK_KIND = "watch.port_ask"
"""The kind of the stream wake an ask sends, its group the host's id: what
the host's control stream waits on."""

LEG_KIND = "watch.port_relay"
"""The kind of the stream wake a leg's frame sends, its group the relay's
id, with the leg's side after a dot."""


class Side(StrEnum):
    """Which way a leg's frames go."""

    TO_HOST = "to_host"  # the viewer's request, and its messages
    TO_VIEWER = "to_viewer"  # the workspace's answer, and its messages


class RelayLegInterface(ABC):
    """One way of one relay. A leg's frames are numbered in the order its one
    sender sends them, and read in that order: a reader that finds one
    missing, which the cache let go, ends the relay (`RelayBroken`)."""

    @abstractmethod
    async def send(self, frame: bytes) -> None:
        """Appends the next frame, and wakes the reader."""
        ...

    @abstractmethod
    async def receive(self, deadline: datetime) -> bytes:
        """The next frame, as soon as it lands. `TimeoutError` when none
        lands by `deadline`; `RelayBroken` when the cache let it go."""
        ...


class PortRelayInterface(ABC):
    @abstractmethod
    @stageless
    async def ask(self, org_id: UUID, host_id: UUID, ask: RelayAsk) -> None:
        """System-internal: puts the ask where the host's control stream
        reads it, and wakes that stream. The gateway admitted the request
        first, so no principal asks here."""
        ...

    @abstractmethod
    @stageless
    async def asks(self, host_id: UUID) -> list[RelayAsk]:
        """System-internal: the asks of the host's still open, oldest first."""
        ...

    @abstractmethod
    @stageless
    async def ask_of(self, host_id: UUID, relay_id: UUID) -> RelayAsk | None:
        """System-internal: the ask of the relay, when it is the host's and
        still open."""
        ...

    @abstractmethod
    @stageless
    def leg(self, org_id: UUID, relay_id: UUID, side: Side) -> RelayLegInterface:
        """System-internal: one way of the relay, for its sender or its reader."""
        ...

    @abstractmethod
    @stageless
    async def end(self, host_id: UUID, relay_id: UUID) -> None:
        """System-internal: ends the relay, its ask and both its legs at
        once."""
        ...
