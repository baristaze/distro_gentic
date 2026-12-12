"""The watch swimlane: how a person sees and steers a running session
beyond the messages its inbox takes. A viewer reads the session's open
streams through a short-lived handle scoped to that session, a read and
never a push, while the realtime channel carries every change. A person
takes control: the agent stands down, its loop parked on a hand-over,
and the person's commands run as `exec` work on the host that holds the
workspace, each recorded as a run attributed to them. Giving it back
turns their summary into a message the agent reads on resume. A product's
claimant appends to its kind's stream for the item it holds, and a viewer
reads it by a handle to that item's streams, as a session's are read. A
claimant reads, for the item it holds, the streams of a kind its own kind
reads."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from uuid import UUID

from acme.om.agent_sessions.types.agent_session import AgentSession
from acme.om.context import RequestContext, TenantContext, transition
from acme.om.exec_relay.types.exec import ExecProgress
from acme.om.hosts.types.host import ClaimantIdentity
from acme.om.watch.relay import PortRelayInterface
from acme.om.watch.types.control import HandCommand, HandRun
from acme.om.watch.types.live import (
    Appended,
    ItemPage,
    ItemRead,
    ItemSeen,
    LivePage,
    LiveRead,
    Seen,
)
from acme.om.watch.types.port import PortAdmission, PortRead


class WatchManagerInterface(ABC):
    # The live read.

    @abstractmethod
    async def open_live(self, ctx: TenantContext, agent_session_id: UUID) -> LiveRead:
        """A handle to the session's open streams, for a viewer who may read
        the session, that lasts the options' lifetime. A session the viewer
        cannot see is `NotFound`; a platform with no signing key is
        `Unavailable`."""
        ...

    @abstractmethod
    @transition
    async def read_live(self, rctx: RequestContext, handle: str, seen: Sequence[Seen]) -> LivePage:
        """System-internal: the open streams of the one session the handle
        names, each from the part after the last `seen` names for it. The
        handle is the authority, as a presigned URL is, so this runs below
        any principal. A handle that does not verify, or has expired, is
        `LiveReadRefused`, and reads nothing."""
        ...

    # A workspace's port, by a handle, through the gateway.

    @abstractmethod
    async def open_port(self, ctx: TenantContext, agent_session_id: UUID) -> PortRead:
        """A handle to the port the session's kind declares, for a viewer who
        may read the session, and the session's own origin it is reached
        at. Minting it holds the session's instance past its grace until the
        handle lapses. A session the viewer cannot see is `NotFound`; one
        whose kind declares no port is `ValidationFailed`; a platform with
        no signing key, or no origin for ports, is `Unavailable`."""
        ...

    @abstractmethod
    @transition
    async def admit_port(
        self, rctx: RequestContext, handle: str, agent_session_id: UUID
    ) -> PortAdmission:
        """System-internal: the gateway's check of a request that reached the
        origin of `agent_session_id`: the handle's signature, then its
        expiry, then that it names that session, then that the session's
        kind still declares the port it names. Any of them failing is
        `PortRefused`, as is a session gone from its tenant; no host holding
        the session's workspace is `PortUnserved`."""
        ...

    @abstractmethod
    def port_relay(self) -> PortRelayInterface:
        """System-internal: the relay that carries an admitted request to the
        host and its answer back. `Unavailable` where none is wired."""
        ...

    # A product's streams, by the item a claimant holds.

    @abstractmethod
    @transition
    async def append_as(
        self,
        rctx: RequestContext,
        claimant: ClaimantIdentity,
        item_id: UUID,
        kind: str,
        appended: Appended,
    ) -> None:
        """System-internal: the claimant appends to a stream of `kind` for
        the item it holds, in that item's group, under the kind's bounds. A
        kind its own kind does not write, the step's, and one nobody
        registered are `NotFound`, as is an item it does not hold: another
        claimant's, another tenant's, one handed back, or one its revoked
        identity held (`hosts.held_as`). Its own item under a lapsed lease,
        or a token the claim no longer carries, is `LeaseLost`. More than
        `MAX_APPEND_ENTRIES` entries, or `MAX_APPEND_BYTES` of them, is
        `ValidationFailed`, and an entry whose bytes do not match the
        `stream_part` crossing it declared is `CrossingRefused`; either
        lands nothing."""
        ...

    @abstractmethod
    @transition
    async def read_as(
        self,
        rctx: RequestContext,
        claimant: ClaimantIdentity,
        item_id: UUID,
        kind: str,
        claim_token: UUID,
        seen: Sequence[ItemSeen],
    ) -> ItemPage:
        """System-internal: the claimant reads the item's open streams of
        `kind`, each from the entry after the last `seen` names for it, for
        the item it holds under `claim_token` with a live lease. A kind its
        own kind does not read, the step's, and one nobody registered are
        `NotFound`, as is an item it does not hold (`hosts.held_as`), one
        held under another token, and its own item under a lapsed lease:
        a claimant reads nothing of an item it no longer holds."""
        ...

    @abstractmethod
    async def open_item_live(self, ctx: TenantContext, item_id: UUID, kind: str) -> ItemRead:
        """A handle to the item's streams of a kind a claimant writes, for a
        viewer who may read the item's tenant, that lasts the options'
        lifetime. An item of another tenant, and a kind no claimant writes,
        are `NotFound`; a platform with no signing key is `Unavailable`."""
        ...

    @abstractmethod
    @transition
    async def read_item_live(
        self, rctx: RequestContext, handle: str, seen: Sequence[ItemSeen]
    ) -> ItemPage:
        """System-internal: the open streams the handle names, each from
        the entry after the last `seen` names for it. The handle is the
        authority, as a session's is; one that does not verify as an item's,
        or has expired, is `LiveReadRefused`, and reads nothing."""
        ...

    # Take control, give back.

    @abstractmethod
    async def take_control(self, ctx: TenantContext, agent_session_id: UUID) -> AgentSession:
        """A person, in person, who may instruct the session takes its
        environment: a new writer epoch fences the run that held the loop,
        which parks on a hand-over, and what that run's items still run on the
        host is stopped over its control stream and answered `interrupted`;
        the session, its workspace, and its evidence stay as they are. A
        workspace kept by snapshots, which a host holds, is restored from the
        latest snapshot its history names before it is handed over, as its
        next run's would be, unless something touched it since:
        `IsolationRefused` while the host has not restored it in time, and
        `AgentWorkspaceLost` when its store lost it, each with nothing handed
        over. Parked on a hand-over already, it stays, and nothing is
        restored over the person's work; one another person holds is
        `Conflict`. Audited as that person."""
        ...

    @abstractmethod
    async def run_command(
        self, ctx: TenantContext, agent_session_id: UUID, command: HandCommand
    ) -> HandRun:
        """A command the person runs while the agent stands down: audited as
        theirs before it is sent, then sent as unsafe `exec` work marked as
        a person's, which the host's owner may refuse, to the host that
        holds the workspace, in the workspace's pinned isolation, under the
        session's writer epoch, so it runs once and a run that
        takes the session after it fences it. The same key sent again meets
        the same run. `NotHandedOver` unless the session is parked on a
        hand-over; `NoWorkspaceHost` when no host holds its workspace."""
        ...

    @abstractmethod
    async def command(
        self, ctx: TenantContext, agent_session_id: UUID, key: UUID, after_seq: int
    ) -> ExecProgress:
        """How the session's command under `key` stands, for a viewer of the
        session: its state, the parts of its output after `after_seq`, and
        how it ended once it has. `NotFound` for a key the session sent
        nothing under."""
        ...

    @abstractmethod
    async def give_back(
        self, ctx: TenantContext, agent_session_id: UUID, summary: str, stop: bool = False
    ) -> AgentSession:
        """The person gives the environment back: their summary arrives as
        their message, an `environment_changed` step says a person acted
        there, and the hand-over is cleared, so the next run continues the
        loop under a new epoch that fences any command of theirs no host
        took yet. A command of theirs a host still runs refuses it,
        `CommandRunning`, unless `stop` asks it stopped first, answered
        `interrupted`. Audited as that person. Only the hand-over's holder
        gives it back (`NotAuthorized`), and anyone in person one that names
        no holder. `ValidationFailed` for a session not handed over."""
        ...
