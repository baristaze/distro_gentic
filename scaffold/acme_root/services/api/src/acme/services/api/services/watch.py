"""The watch service: a live read of a session's open streams by a scoped
handle, and take control, a command by hand, and give back, in views. The
read answers to the handle alone; every other call is the person's. A
product's claimant appends to its kind's stream for the item it holds, and
a viewer reads it by a handle to that item's streams. A claimant reads the
streams of a kind its own kind reads, for the item it holds."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from uuid import UUID

from acme.om.context import RequestContext, TenantContext
from acme.om.hosts.types.host import ClaimantIdentity
from acme.om.watch.relay import PortRelayInterface
from acme.om.watch.types.port import PortAdmission
from acme.services.api.types.agent_sessions import AgentSessionView
from acme.services.api.types.hosts import ClaimantAppendRequest
from acme.services.api.types.watch import (
    CommandProgressView,
    CommandRequest,
    ControlGiveBackRequest,
    HandRunView,
    ItemPageView,
    ItemReadView,
    LivePageView,
    LiveReadView,
    PortReadView,
)


class WatchServiceInterface(ABC):
    @abstractmethod
    async def open_live(self, ctx: TenantContext, agent_session_id: UUID) -> LiveReadView: ...

    @abstractmethod
    async def open_port(self, ctx: TenantContext, agent_session_id: UUID) -> PortReadView: ...

    @abstractmethod
    async def admit_port(
        self, rctx: RequestContext, handle: str, agent_session_id: UUID
    ) -> PortAdmission: ...

    @abstractmethod
    def port_relay(self) -> PortRelayInterface: ...

    @abstractmethod
    async def read_live(
        self, rctx: RequestContext, handle: str, after: Sequence[str]
    ) -> LivePageView:
        """The open streams of the handle's session. Each of `after` is
        `<agent_step_id>:<last>`, the `last` of the last part read of one stream;
        one that is not is refused."""
        ...

    @abstractmethod
    async def append_as(
        self,
        rctx: RequestContext,
        claimant: ClaimantIdentity,
        item_id: UUID,
        kind: str,
        body: ClaimantAppendRequest,
    ) -> None: ...

    @abstractmethod
    async def read_as(
        self,
        rctx: RequestContext,
        claimant: ClaimantIdentity,
        item_id: UUID,
        kind: str,
        claim_token: UUID,
        after: Sequence[str],
    ) -> ItemPageView:
        """The open streams of the kind for the item the claimant holds.
        Each of `after` is `<stream>:<last>`, the number of the last entry
        read of one stream; one that is not is refused."""
        ...

    @abstractmethod
    async def open_item_live(
        self, ctx: TenantContext, item_id: UUID, kind: str
    ) -> ItemReadView: ...

    @abstractmethod
    async def read_item_live(
        self, rctx: RequestContext, handle: str, after: Sequence[str]
    ) -> ItemPageView:
        """The open streams the handle names. Each of `after` is
        `<stream>:<last>`, the number of the last entry read of one stream;
        one that is not is refused."""
        ...

    @abstractmethod
    async def take_control(
        self, ctx: TenantContext, agent_session_id: UUID
    ) -> AgentSessionView: ...

    @abstractmethod
    async def run_command(
        self, ctx: TenantContext, agent_session_id: UUID, body: CommandRequest, key: UUID
    ) -> HandRunView:
        """The command under `key`, the id the idempotency record minted."""
        ...

    @abstractmethod
    async def command(
        self, ctx: TenantContext, agent_session_id: UUID, key: UUID, after_seq: int
    ) -> CommandProgressView: ...

    @abstractmethod
    async def give_back(
        self, ctx: TenantContext, agent_session_id: UUID, body: ControlGiveBackRequest
    ) -> AgentSessionView: ...
